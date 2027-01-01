"""Update the PostGIS extension to the version shipped by the database image

Revision ID: 0005
Revises: 0004
Create Date: 2027-01-01

Upgrading the postgis/postgis image replaces the library but leaves the extension in
each database at its old version until ALTER EXTENSION ... UPDATE runs. This makes the
update part of the normal migration step; it does nothing if the extension is current.
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER EXTENSION postgis UPDATE")


def downgrade() -> None:
    # Extensions are not downgraded; the previous library is no longer installed.
    pass
