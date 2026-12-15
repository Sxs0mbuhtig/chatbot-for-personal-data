from logging.config import fileConfig

from sqlalchemy import engine_from_config, pool

from alembic import context

# Guard: If imported by pytest or outside of alembic execution, exit safely
if not context.is_offline_mode() and not hasattr(context, "config"):
    # Safe fallback during non-alembic imports
    target_metadata = None
else:
    # Safe to configure when running under alembic CLI
    config = context.config
    if config.config_file_name is not None:
        fileConfig(config.config_file_name)

    # If you eventually add SQLAlchemy models, import Base here safely:
    try:
        from app.corpus.db_config import Base

        target_metadata = Base.metadata
    except ImportError:
        target_metadata = None


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
    url = context.config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"sqlite_batch_mode": True},
        render_as_batch=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""
    conf = context.config
    connectable = engine_from_config(
        conf.get_section(conf.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=True,  # CRITICAL for SQLite DDL alterations
        )

        with context.begin_transaction():
            context.run_migrations()
