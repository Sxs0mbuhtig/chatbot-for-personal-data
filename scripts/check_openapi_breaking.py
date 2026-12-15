#!/usr/bin/env python3
"""OpenAPI 3.1 Breaking-Change Diff Guard for km_lexicon (Phase 4.2.A.2).

Compares a candidate OpenAPI 3.1 contract (from file or live FastAPI app) against
a committed baseline file or a git revision (`git show <base-ref>:<path>`).

Breaking changes detected:
  1. Removed path/endpoint
  2. Removed HTTP method on an existing path
  3. Newly required query/path/header/cookie parameter
  4. Changed parameter type or tightened parameter enum values
  5. Newly required requestBody or newly required requestBody property
  6. Tightened request property type, narrowed request enum, or narrowed numeric/string bounds
  7. Removed response status code (2xx/3xx) or removed response media type
  8. Removed or renamed response schema property, or tightened response type/enum

Intentional breaking changes are permitted ONLY when explicitly acknowledged via:
  - Environment variable: ALLOW_BREAKING_OPENAPI=1 (or true/yes)
  - CLI flag: --allow-breaking
  - Major version bump in `info.version` (e.g., 1.x.y -> 2.0.0) when --allow-major-bump is active (default: True)
  - Explicit acknowledgment manifest file (e.g., openapi/breaking_acknowledgments.json) matching the change fingerprint or version
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

HTTP_METHODS = {"get", "put", "post", "delete", "options", "head", "patch", "trace"}


@dataclass(frozen=True)
class BreakingChange:
    code: str
    location: str
    message: str


def _is_truthy(val: str | None) -> bool:
    if not val:
        return False
    return val.strip().lower() in {"1", "true", "yes", "on"}


def _parse_semver_major(version_str: Any) -> int | None:
    if not isinstance(version_str, str):
        return None
    cleaned = version_str.strip().lstrip("vV")
    head = cleaned.split("-", 1)[0].split("+", 1)[0]
    parts = head.split(".")
    if not parts or not parts[0].isdigit():
        return None
    return int(parts[0])


def _load_json_from_file(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"OpenAPI spec file not found: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise TypeError(f"Expected JSON object in {path}, got {type(data).__name__}")
    return data


def _load_json_from_git(
    git_ref: str, spec_rel_path: str, repo_root: Path
) -> dict[str, Any]:
    rev_spec = f"{git_ref}:{spec_rel_path}"
    proc = subprocess.run(
        ["git", "show", rev_spec],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"Failed to load baseline OpenAPI spec from git '{rev_spec}': {proc.stderr.strip()}"
        )
    data = json.loads(proc.stdout)
    if not isinstance(data, dict):
        raise TypeError(
            f"Expected JSON object from git '{rev_spec}', got {type(data).__name__}"
        )
    return data


def _load_live_app_openapi() -> dict[str, Any]:
    from main import app  # pylint: disable=import-outside-toplevel

    spec = app.openapi()
    if not isinstance(spec, dict):
        raise TypeError("FastAPI app.openapi() did not return a dict")
    return spec


def _resolve_ref(node: Any, root: dict[str, Any], seen: set[str] | None = None) -> Any:
    if not isinstance(node, dict):
        return node
    ref = node.get("$ref")
    if not isinstance(ref, str) or not ref.startswith("#/"):
        return node
    seen = seen or set()
    if ref in seen:
        return node
    seen.add(ref)

    target: Any = root
    for part in ref[2:].split("/"):
        unescaped = part.replace("~1", "/").replace("~0", "~")
        if isinstance(target, dict) and unescaped in target:
            target = target[unescaped]
        else:
            return node

    resolved = _resolve_ref(target, root, seen)
    if isinstance(resolved, dict):
        merged = dict(resolved)
        for k, v in node.items():
            if k != "$ref":
                merged[k] = v
        return merged
    return resolved


def _extract_effective_types(schema: dict[str, Any], root: dict[str, Any]) -> set[str]:
    schema = _resolve_ref(schema, root)
    if not isinstance(schema, dict):
        return set()

    types: set[str] = set()
    raw_type = schema.get("type")
    if isinstance(raw_type, str):
        types.add(raw_type)
    elif isinstance(raw_type, list):
        types.update(str(t) for t in raw_type if isinstance(t, str))

    for combinator in ("anyOf", "oneOf", "allOf"):
        branches = schema.get(combinator)
        if isinstance(branches, list):
            for branch in branches:
                types.update(_extract_effective_types(branch, root))

    return types


def _collect_object_properties(
    schema: dict[str, Any], root: dict[str, Any]
) -> tuple[dict[str, dict[str, Any]], set[str]]:
    """Flatten direct properties and allOf/anyOf/oneOf object schemas conservatively."""
    schema = _resolve_ref(schema, root)
    if not isinstance(schema, dict):
        return {}, set()

    props: dict[str, dict[str, Any]] = {}
    required: set[str] = set()

    raw_props = schema.get("properties")
    if isinstance(raw_props, dict):
        for k, v in raw_props.items():
            if isinstance(v, dict):
                props[str(k)] = v

    raw_req = schema.get("required")
    if isinstance(raw_req, list):
        required.update(str(r) for r in raw_req)

    all_of = schema.get("allOf")
    if isinstance(all_of, list):
        for branch in all_of:
            b_props, b_req = _collect_object_properties(branch, root)
            props.update(b_props)
            required.update(b_req)

    return props, required


def _compare_schema_node(
    base_schema: dict[str, Any],
    cand_schema: dict[str, Any],
    base_root: dict[str, Any],
    cand_root: dict[str, Any],
    location: str,
    direction: str,
    findings: list[BreakingChange],
    visited: set[tuple[str, str]] | None = None,
) -> None:
    """Compare a request or response schema recursively for breaking changes."""
    visited = visited or set()
    base_ref = base_schema.get("$ref") if isinstance(base_schema, dict) else None
    cand_ref = cand_schema.get("$ref") if isinstance(cand_schema, dict) else None
    if isinstance(base_ref, str) and isinstance(cand_ref, str):
        pair = (f"{direction}:{base_ref}", f"{direction}:{cand_ref}")
        if pair in visited:
            return
        visited.add(pair)

    base_res = _resolve_ref(base_schema, base_root)
    cand_res = _resolve_ref(cand_schema, cand_root)
    if not isinstance(base_res, dict) or not isinstance(cand_res, dict):
        return

    base_types = _extract_effective_types(base_res, base_root)
    cand_types = _extract_effective_types(cand_res, cand_root)
    if base_types and cand_types:
        # Removing previously accepted/returned types is breaking
        removed_types = base_types - cand_types
        if removed_types:
            findings.append(
                BreakingChange(
                    code="TYPE_NARROWED_OR_CHANGED",
                    location=location,
                    message=(
                        f"Allowed types narrowed/changed from {sorted(base_types)} "
                        f"to {sorted(cand_types)} (removed: {sorted(removed_types)})"
                    ),
                )
            )

    # Enum tightening check
    base_enum = base_res.get("enum")
    cand_enum = cand_res.get("enum")
    if isinstance(base_enum, list):
        if not isinstance(cand_enum, list):
            if direction == "response":
                findings.append(
                    BreakingChange(
                        code="RESPONSE_ENUM_UNBOUNDED",
                        location=location,
                        message=f"Response enum {base_enum} was widened to unbounded type",
                    )
                )
        else:
            removed_vals = [v for v in base_enum if v not in cand_enum]
            if removed_vals and direction == "request":
                findings.append(
                    BreakingChange(
                        code="REQUEST_ENUM_TIGHTENED",
                        location=location,
                        message=f"Request enum values removed: {removed_vals!r}",
                    )
                )
            added_vals = [v for v in cand_enum if v not in base_enum]
            if added_vals and direction == "response":
                findings.append(
                    BreakingChange(
                        code="RESPONSE_ENUM_EXPANDED",
                        location=location,
                        message=f"New undocumented response enum values added: {added_vals!r}",
                    )
                )

    # Request constraint tightening checks
    if direction == "request":
        for bound_key, op_desc in (
            ("minLength", "increased"),
            ("minimum", "increased"),
        ):
            b_val = base_res.get(bound_key)
            c_val = cand_res.get(bound_key)
            if isinstance(c_val, (int, float)) and (
                not isinstance(b_val, (int, float)) or c_val > b_val
            ):
                findings.append(
                    BreakingChange(
                        code="REQUEST_CONSTRAINT_TIGHTENED",
                        location=location,
                        message=f"Constraint '{bound_key}' {op_desc} from {b_val!r} to {c_val!r}",
                    )
                )
        for bound_key, op_desc in (
            ("maxLength", "decreased"),
            ("maximum", "decreased"),
        ):
            b_val = base_res.get(bound_key)
            c_val = cand_res.get(bound_key)
            if isinstance(c_val, (int, float)) and (
                not isinstance(b_val, (int, float)) or c_val < b_val
            ):
                findings.append(
                    BreakingChange(
                        code="REQUEST_CONSTRAINT_TIGHTENED",
                        location=location,
                        message=f"Constraint '{bound_key}' {op_desc} from {b_val!r} to {c_val!r}",
                    )
                )

    # Object property checks
    base_props, base_req = _collect_object_properties(base_res, base_root)
    cand_props, cand_req = _collect_object_properties(cand_res, cand_root)

    if direction == "request":
        newly_required = sorted(cand_req - base_req)
        for prop_name in newly_required:
            findings.append(
                BreakingChange(
                    code="NEW_REQUIRED_REQUEST_FIELD",
                    location=f"{location}.{prop_name}",
                    message=f"Request field '{prop_name}' became required",
                )
            )
    elif direction == "response":
        for prop_name in sorted(base_props.keys()):
            if prop_name not in cand_props:
                findings.append(
                    BreakingChange(
                        code="REMOVED_RESPONSE_FIELD",
                        location=f"{location}.{prop_name}",
                        message=f"Response field '{prop_name}' was removed or renamed",
                    )
                )
        for prop_name in sorted(base_req - cand_req):
            if prop_name in cand_props:
                findings.append(
                    BreakingChange(
                        code="RESPONSE_FIELD_BECAME_OPTIONAL",
                        location=f"{location}.{prop_name}",
                        message=f"Previously required response field '{prop_name}' is no longer required",
                    )
                )

    for prop_name in sorted(set(base_props.keys()) & set(cand_props.keys())):
        _compare_schema_node(
            base_props[prop_name],
            cand_props[prop_name],
            base_root,
            cand_root,
            location=f"{location}.{prop_name}",
            direction=direction,
            findings=findings,
            visited=visited,
        )

    # Array items recursion
    if (
        "items" in base_res
        and "items" in cand_res
        and isinstance(base_res["items"], dict)
        and isinstance(cand_res["items"], dict)
    ):
        _compare_schema_node(
            base_res["items"],
            cand_res["items"],
            base_root,
            cand_root,
            location=f"{location}[]",
            direction=direction,
            findings=findings,
            visited=visited,
        )


def _index_parameters(
    op_obj: dict[str, Any], path_item: dict[str, Any], root: dict[str, Any]
) -> dict[tuple[str, str], dict[str, Any]]:
    indexed: dict[tuple[str, str], dict[str, Any]] = {}
    for source in (path_item.get("parameters", []), op_obj.get("parameters", [])):
        if not isinstance(source, list):
            continue
        for raw_param in source:
            param = _resolve_ref(raw_param, root)
            if not isinstance(param, dict):
                continue
            name = param.get("name")
            location = param.get("in")
            if isinstance(name, str) and isinstance(location, str):
                indexed[(location, name)] = param
    return indexed


def detect_breaking_changes(
    baseline: dict[str, Any], candidate: dict[str, Any]
) -> list[BreakingChange]:
    findings: list[BreakingChange] = []

    base_paths = baseline.get("paths", {})
    cand_paths = candidate.get("paths", {})
    if not isinstance(base_paths, dict) or not isinstance(cand_paths, dict):
        return findings

    for path_str in sorted(base_paths.keys()):
        if path_str not in cand_paths:
            findings.append(
                BreakingChange(
                    code="REMOVED_ENDPOINT",
                    location=path_str,
                    message=f"Endpoint '{path_str}' was removed",
                )
            )
            continue

        base_path_item = base_paths.get(path_str, {})
        cand_path_item = cand_paths.get(path_str, {})
        if not isinstance(base_path_item, dict) or not isinstance(cand_path_item, dict):
            continue

        for method in sorted(HTTP_METHODS):
            if method not in base_path_item:
                continue
            if method not in cand_path_item:
                findings.append(
                    BreakingChange(
                        code="REMOVED_HTTP_METHOD",
                        location=f"{method.upper()} {path_str}",
                        message=f"HTTP method {method.upper()} was removed from '{path_str}'",
                    )
                )
                continue

            base_op = base_path_item[method]
            cand_op = cand_path_item[method]
            if not isinstance(base_op, dict) or not isinstance(cand_op, dict):
                continue

            op_loc = f"{method.upper()} {path_str}"

            # 1. Parameters check
            base_params = _index_parameters(base_op, base_path_item, baseline)
            cand_params = _index_parameters(cand_op, cand_path_item, candidate)

            for (param_in, param_name), c_param in sorted(cand_params.items()):
                c_required = bool(c_param.get("required", False))
                if (param_in, param_name) not in base_params:
                    if c_required:
                        findings.append(
                            BreakingChange(
                                code="NEW_REQUIRED_PARAMETER",
                                location=f"{op_loc} param({param_in}:{param_name})",
                                message=f"New required {param_in} parameter '{param_name}' added",
                            )
                        )
                else:
                    b_param = base_params[(param_in, param_name)]
                    b_required = bool(b_param.get("required", False))
                    if not b_required and c_required:
                        findings.append(
                            BreakingChange(
                                code="PARAMETER_BECAME_REQUIRED",
                                location=f"{op_loc} param({param_in}:{param_name})",
                                message=f"Optional {param_in} parameter '{param_name}' became required",
                            )
                        )
                    b_schema = b_param.get("schema")
                    c_schema = c_param.get("schema")
                    if isinstance(b_schema, dict) and isinstance(c_schema, dict):
                        _compare_schema_node(
                            b_schema,
                            c_schema,
                            baseline,
                            candidate,
                            location=f"{op_loc} param({param_in}:{param_name})",
                            direction="request",
                            findings=findings,
                        )

            # 2. Request body check
            base_rb = _resolve_ref(base_op.get("requestBody"), baseline)
            cand_rb = _resolve_ref(cand_op.get("requestBody"), candidate)

            if not isinstance(base_rb, dict) and isinstance(cand_rb, dict):
                if bool(cand_rb.get("required", False)):
                    findings.append(
                        BreakingChange(
                            code="NEW_REQUIRED_REQUEST_BODY",
                            location=f"{op_loc} requestBody",
                            message="Required requestBody added where none existed previously",
                        )
                    )
            elif isinstance(base_rb, dict) and isinstance(cand_rb, dict):
                if not bool(base_rb.get("required", False)) and bool(
                    cand_rb.get("required", False)
                ):
                    findings.append(
                        BreakingChange(
                            code="REQUEST_BODY_BECAME_REQUIRED",
                            location=f"{op_loc} requestBody",
                            message="Optional requestBody became required",
                        )
                    )
                base_content = base_rb.get("content", {})
                cand_content = cand_rb.get("content", {})
                if isinstance(base_content, dict) and isinstance(cand_content, dict):
                    for media_type, b_media in sorted(base_content.items()):
                        if media_type not in cand_content:
                            findings.append(
                                BreakingChange(
                                    code="REMOVED_REQUEST_MEDIA_TYPE",
                                    location=f"{op_loc} requestBody[{media_type}]",
                                    message=f"Accepted request media type '{media_type}' removed",
                                )
                            )
                            continue
                        c_media = cand_content[media_type]
                        if (
                            isinstance(b_media, dict)
                            and isinstance(c_media, dict)
                            and isinstance(b_media.get("schema"), dict)
                            and isinstance(c_media.get("schema"), dict)
                        ):
                            _compare_schema_node(
                                b_media["schema"],
                                c_media["schema"],
                                baseline,
                                candidate,
                                location=f"{op_loc} requestBody[{media_type}]",
                                direction="request",
                                findings=findings,
                            )

            # 3. Responses check
            base_resps = base_op.get("responses", {})
            cand_resps = cand_op.get("responses", {})
            if isinstance(base_resps, dict) and isinstance(cand_resps, dict):
                for status_code, raw_b_resp in sorted(base_resps.items()):
                    if status_code not in cand_resps:
                        findings.append(
                            BreakingChange(
                                code="REMOVED_RESPONSE_STATUS",
                                location=f"{op_loc} response[{status_code}]",
                                message=f"Response status '{status_code}' was removed",
                            )
                        )
                        continue
                    b_resp = _resolve_ref(raw_b_resp, baseline)
                    c_resp = _resolve_ref(cand_resps[status_code], candidate)
                    if not isinstance(b_resp, dict) or not isinstance(c_resp, dict):
                        continue

                    b_content = b_resp.get("content", {})
                    c_content = c_resp.get("content", {})
                    if isinstance(b_content, dict) and isinstance(c_content, dict):
                        for media_type, b_media in sorted(b_content.items()):
                            if media_type not in c_content:
                                findings.append(
                                    BreakingChange(
                                        code="REMOVED_RESPONSE_MEDIA_TYPE",
                                        location=f"{op_loc} response[{status_code}][{media_type}]",
                                        message=f"Response media type '{media_type}' removed",
                                    )
                                )
                                continue
                            c_media = c_content[media_type]
                            if (
                                isinstance(b_media, dict)
                                and isinstance(c_media, dict)
                                and isinstance(b_media.get("schema"), dict)
                                and isinstance(c_media.get("schema"), dict)
                            ):
                                _compare_schema_node(
                                    b_media["schema"],
                                    c_media["schema"],
                                    baseline,
                                    candidate,
                                    location=f"{op_loc} response[{status_code}][{media_type}]",
                                    direction="response",
                                    findings=findings,
                                )

    return findings


def compute_findings_fingerprint(findings: list[BreakingChange]) -> str:
    canonical = json.dumps(
        [asdict(f) for f in findings], sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def check_acknowledgment(
    baseline: dict[str, Any],
    candidate: dict[str, Any],
    findings: list[BreakingChange],
    *,
    allow_breaking_flag: bool,
    allow_major_bump: bool,
    ack_manifest_path: Path | None,
) -> tuple[bool, str]:
    if allow_breaking_flag or _is_truthy(os.getenv("ALLOW_BREAKING_OPENAPI")):
        return (
            True,
            "Explicit override via --allow-breaking or ALLOW_BREAKING_OPENAPI=1",
        )

    if allow_major_bump:
        base_ver = baseline.get("info", {}).get("version")
        cand_ver = candidate.get("info", {}).get("version")
        base_major = _parse_semver_major(base_ver)
        cand_major = _parse_semver_major(cand_ver)
        if (
            base_major is not None
            and cand_major is not None
            and cand_major > base_major
        ):
            return (
                True,
                f"Major API version bump detected ({base_ver} -> {cand_ver})",
            )

    if ack_manifest_path and ack_manifest_path.exists():
        try:
            manifest = json.loads(ack_manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            return (
                False,
                f"Failed to parse acknowledgment manifest {ack_manifest_path}: {exc}",
            )

        fingerprint = compute_findings_fingerprint(findings)
        cand_ver = str(candidate.get("info", {}).get("version", ""))
        entries = manifest.get("acknowledged", []) if isinstance(manifest, dict) else []
        if isinstance(entries, list):
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                if entry.get("fingerprint") == fingerprint and entry.get("approved_by"):
                    return (
                        True,
                        f"Matched approved fingerprint '{fingerprint}' in {ack_manifest_path}",
                    )
                if (
                    cand_ver
                    and entry.get("version") == cand_ver
                    and entry.get("allow_all_for_version") is True
                ):
                    return (
                        True,
                        f"Matched version-level acknowledgment for '{cand_ver}' in {ack_manifest_path}",
                    )

    return False, "No explicit breaking-change acknowledgment provided"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Guard against unacknowledged breaking changes in OpenAPI 3.1 contracts."
    )
    parser.add_argument(
        "--baseline",
        type=Path,
        default=REPO_ROOT / "openapi" / "v1" / "openapi.json",
        help="Path to baseline OpenAPI JSON file (default: openapi/v1/openapi.json).",
    )
    parser.add_argument(
        "--git-base",
        type=str,
        default=None,
        help="Optional git revision to load baseline via `git show <git-base>:<spec-rel-path>` (e.g., origin/main or HEAD~1).",
    )
    parser.add_argument(
        "--git-spec-path",
        type=str,
        default="openapi/v1/openapi.json",
        help="Repository-relative path of the spec inside --git-base (default: openapi/v1/openapi.json).",
    )
    parser.add_argument(
        "--candidate",
        type=Path,
        default=None,
        help="Path to candidate OpenAPI JSON file. If omitted, generates live spec from main:app.",
    )
    parser.add_argument(
        "--allow-breaking",
        action="store_true",
        help="Explicitly acknowledge and allow breaking changes.",
    )
    parser.add_argument(
        "--no-major-bump-bypass",
        action="store_true",
        help="Do not automatically allow breaking changes on a major info.version bump.",
    )
    parser.add_argument(
        "--ack-manifest",
        type=Path,
        default=REPO_ROOT / "openapi" / "breaking_acknowledgments.json",
        help="Path to optional breaking-change acknowledgment manifest JSON.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        help="Emit structured JSON report to stdout.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    try:
        if args.git_base:
            baseline = _load_json_from_git(args.git_base, args.git_spec_path, REPO_ROOT)
        else:
            baseline = _load_json_from_file(args.baseline)

        if args.candidate is not None:
            candidate = _load_json_from_file(args.candidate)
        else:
            candidate = _load_live_app_openapi()
    except (OSError, RuntimeError, ValueError, TypeError, KeyError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    findings = detect_breaking_changes(baseline, candidate)
    fingerprint = compute_findings_fingerprint(findings)

    if not findings:
        if args.json_output:
            print(
                json.dumps(
                    {
                        "status": "ok",
                        "breaking_changes": [],
                        "acknowledged": False,
                        "fingerprint": fingerprint,
                    },
                    indent=2,
                )
            )
        else:
            print("OK: No OpenAPI 3.1 breaking changes detected.")
        return 0

    acknowledged, ack_reason = check_acknowledgment(
        baseline,
        candidate,
        findings,
        allow_breaking_flag=args.allow_breaking,
        allow_major_bump=not args.no_major_bump_bypass,
        ack_manifest_path=args.ack_manifest,
    )

    if args.json_output:
        print(
            json.dumps(
                {
                    "status": "acknowledged" if acknowledged else "blocked",
                    "acknowledged": acknowledged,
                    "acknowledgment_reason": ack_reason,
                    "fingerprint": fingerprint,
                    "breaking_changes": [asdict(f) for f in findings],
                },
                indent=2,
            )
        )
    else:
        header = (
            f"WARN (ACKNOWLEDGED): {len(findings)} breaking change(s) permitted — {ack_reason}"
            if acknowledged
            else f"FAIL: {len(findings)} unacknowledged OpenAPI 3.1 breaking change(s) detected (fingerprint={fingerprint}):"
        )
        print(header, file=sys.stderr if not acknowledged else sys.stdout)
        for item in findings:
            print(
                f"  - [{item.code}] {item.location}: {item.message}",
                file=sys.stderr if not acknowledged else sys.stdout,
            )
        if not acknowledged:
            print(
                "\nTo intentionally allow this change, bump the major version in info.version, "
                "set ALLOW_BREAKING_OPENAPI=1, pass --allow-breaking, or record fingerprint "
                f"'{fingerprint}' in {args.ack_manifest}.",
                file=sys.stderr,
            )

    return 0 if acknowledged else 1


if __name__ == "__main__":
    raise SystemExit(main())
