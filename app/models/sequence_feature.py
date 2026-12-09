"""Sequence feature database model for ReagentVault.

Role: persistence for the annotations on a stored sequence: promoters, tags,
selectable markers, restriction sites, and the cloning sites and linkers used
by vector assembly.

Direction of control: the class maps onto the ``sequence_feature`` table;
services and API layers read and write instances through it.

Known gaps: feature types are validated against the legacy taxonomy by the
service, so lab-defined feature types are not accepted yet. Feature-specific
qualifier tables (for example per-type extra fields) are not modelled.
"""

from datetime import datetime, timezone

from ..db import db


class SequenceFeatureRecord(db.Model):
    """One annotation on a stored sequence.

    The class name carries "Record" because ``SequenceFeature`` is already the
    pure value object of the sequence service.
    """

    __tablename__ = "sequence_feature"
    __table_args__ = (
        # A feature has no resolved position (both zero) or a real one. Start
        # and end are one based and inclusive; direction carries orientation,
        # so an inverted pair is not allowed.
        db.CheckConstraint(
            "(start = 0 AND end = 0) OR (start > 0 AND end >= start)",
            name="ck_sequence_feature_positions",
        ),
        db.CheckConstraint(
            "direction IN ('forward', 'reverse')",
            name="ck_sequence_feature_direction",
        ),
    )

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    sequence_id = db.Column(db.Integer, db.ForeignKey("sequence.id"), nullable=False, index=True)
    # Taxonomy value such as "Promoter", "5' Cloning Site", or "5' Linker".
    feature_type = db.Column(db.String(128), nullable=False)
    # The value of the feature: enzyme name for a cloning site, linker
    # sequence for a linker, "lacO1" for a promoter. Empty when the feature
    # carries no value.
    feature_name = db.Column(db.String(255), nullable=False, default="")
    # One based inclusive coordinates, or zero when unresolved.
    start = db.Column(db.Integer, nullable=False, default=0)
    end = db.Column(db.Integer, nullable=False, default=0)
    direction = db.Column(db.String(8), nullable=False, default="forward")
    # Descriptor pair such as ("Tag Position", "N-terminus").
    descriptor_type = db.Column(db.String(128), nullable=False, default="")
    descriptor_name = db.Column(db.String(255), nullable=False, default="")
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    sequence = db.relationship("Sequence", back_populates="features")

    def __repr__(self) -> str:
        """Return a human readable representation of this feature record."""
        return f"<SequenceFeatureRecord id={self.id} type={self.feature_type} name={self.feature_name}>"

    def to_dict(self) -> dict:
        """Serialize this feature to a JSON compatible dictionary.

        :return: dictionary with the feature fields; the size is the absolute
            difference between end and start, as in the legacy calculation.
            Datetimes are ISO-8601 formatted strings.
        :failure: none.
        """
        return {
            "id": self.id,
            "sequence_id": self.sequence_id,
            "type": self.feature_type,
            "name": self.feature_name,
            "start": self.start,
            "end": self.end,
            "direction": self.direction,
            "size": abs((self.end or 0) - (self.start or 0)),
            "descriptor_type": self.descriptor_type,
            "descriptor_name": self.descriptor_name,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
