"""Add lab and project scoping

Creates the lab, project, and project_member tables, adds project_id to the
reagent, container, and prep tables, and places existing records in a default
lab and project so nothing becomes invisible.

Revision ID: 913430ef2436
Revises: 2e376a87e794
Create Date: 2026-12-12 01:17:00.134051
"""

from alembic import op
import sqlalchemy as sa


# Revision identifiers, used by Alembic.
revision = '913430ef2436'
down_revision = '2e376a87e794'
branch_labels = None
depends_on = None

# The default scope created for existing records. Explicit ids make the
# backfill deterministic on an empty database.
_DEFAULT_LAB_ID = 1
_DEFAULT_PROJECT_ID = 1


def upgrade() -> None:
    """Apply the migration."""
    op.create_table('lab',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('name', sa.String(length=128), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('status', sa.String(length=32), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('lab', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_lab_name'), ['name'], unique=True)

    op.create_table('project',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('lab_id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=128), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('status', sa.String(length=32), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['lab_id'], ['lab.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('lab_id', 'name', name='uq_project_lab_name')
    )
    with op.batch_alter_table('project', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_project_lab_id'), ['lab_id'], unique=False)

    op.create_table('project_member',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('project_id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('access_level', sa.String(length=16), nullable=False),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['project_id'], ['project.id'], ),
    sa.ForeignKeyConstraint(['user_id'], ['user.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('project_id', 'user_id', name='uq_project_member')
    )
    with op.batch_alter_table('project_member', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_project_member_project_id'), ['project_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_project_member_user_id'), ['user_id'], unique=False)

    # Scope columns are nullable at the schema level (SQLite cannot add a NOT
    # NULL column with a foreign key cheaply); the services always assign one.
    with op.batch_alter_table('container', schema=None) as batch_op:
        batch_op.add_column(sa.Column('project_id', sa.Integer(), nullable=True))
        batch_op.create_index(batch_op.f('ix_container_project_id'), ['project_id'], unique=False)
        batch_op.create_foreign_key('fk_container_project_id', 'project', ['project_id'], ['id'])

    with op.batch_alter_table('prep', schema=None) as batch_op:
        batch_op.add_column(sa.Column('project_id', sa.Integer(), nullable=True))
        batch_op.create_index(batch_op.f('ix_prep_project_id'), ['project_id'], unique=False)
        batch_op.create_foreign_key('fk_prep_project_id', 'project', ['project_id'], ['id'])

    with op.batch_alter_table('reagent', schema=None) as batch_op:
        batch_op.add_column(sa.Column('project_id', sa.Integer(), nullable=True))
        batch_op.create_index(batch_op.f('ix_reagent_project_id'), ['project_id'], unique=False)
        batch_op.create_foreign_key('fk_reagent_project_id', 'project', ['project_id'], ['id'])

    # Existing records move into the default project so that turning on the
    # project filter does not hide them.
    op.execute(
        "INSERT INTO lab (id, name, description, status, created_at, updated_at) "
        f"VALUES ({_DEFAULT_LAB_ID}, 'Default Lab', 'Created by the scoping migration', "
        "'ACTIVE', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
    )
    op.execute(
        "INSERT INTO project (id, lab_id, name, description, status, created_at, updated_at) "
        f"VALUES ({_DEFAULT_PROJECT_ID}, {_DEFAULT_LAB_ID}, 'Default Project', "
        "'Created by the scoping migration', 'ACTIVE', CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
    )
    for table in ("reagent", "container", "prep"):
        op.execute(f"UPDATE {table} SET project_id = {_DEFAULT_PROJECT_ID} WHERE project_id IS NULL")


def downgrade() -> None:
    """Revert the migration."""
    with op.batch_alter_table('reagent', schema=None) as batch_op:
        batch_op.drop_constraint('fk_reagent_project_id', type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_reagent_project_id'))
        batch_op.drop_column('project_id')

    with op.batch_alter_table('prep', schema=None) as batch_op:
        batch_op.drop_constraint('fk_prep_project_id', type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_prep_project_id'))
        batch_op.drop_column('project_id')

    with op.batch_alter_table('container', schema=None) as batch_op:
        batch_op.drop_constraint('fk_container_project_id', type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_container_project_id'))
        batch_op.drop_column('project_id')

    with op.batch_alter_table('project_member', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_project_member_user_id'))
        batch_op.drop_index(batch_op.f('ix_project_member_project_id'))

    op.drop_table('project_member')
    with op.batch_alter_table('project', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_project_lab_id'))

    op.drop_table('project')
    with op.batch_alter_table('lab', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_lab_name'))

    op.drop_table('lab')
