"""Sequence database model for ReagentVault.

Role: persistence for the DNA, RNA, and protein sequence records owned by a
reagent, including the frame and coordinates of a translated protein or RNA
window.

Direction of control: the class maps onto the ``sequence`` table; services and
API layers read and write instances through it.

Known gaps: sequence features are owned through the ``SequenceFeatureRecord``
model, but feature-specific qualifier tables are not modelled. Derived values
such as molecular weight, GC content, and melting temperature are not stored,
because the sequence service recomputes them from the sequence text.
"""

from datetime import datetime, timezone

from ..db import db


class Sequence(db.Model):
    """A DNA, RNA, or protein sequence owned by one reagent."""

    __tablename__ = "sequence"
    __table_args__ = (
        # A reagent has at most one sequence per type and role: one vector
        # backbone, one cDNA insert, one protein translation, and so on. The
        # role is what distinguishes several sequences of the same type.
        db.UniqueConstraint(
            "reagent_id",
            "sequence_type",
            "role",
            name="uq_sequence_reagent_type_role",
        ),
    )

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    reagent_id = db.Column(db.Integer, db.ForeignKey("reagent.id"), nullable=False, index=True)
    # One of DNA, RNA, or PROTEIN; the store service validates the value.
    sequence_type = db.Column(db.String(16), nullable=False)
    # The legacy property name this sequence fills, for example "sequence",
    # "cdna insert", "protein translation", "rna sequence", or "protein
    # sequence". It tells apart sequences of the same type on one reagent.
    role = db.Column(db.String(64), nullable=False, default="sequence")
    # Whitespace removed and upper cased by the store service. Ambiguity codes
    # are kept as entered; the calculation functions decide which of them they
    # accept.
    sequence = db.Column(db.Text, nullable=False)
    # Translation frame, one based, and the one based inclusive coordinates of
    # the translated or transcribed window on the parent sequence. Null when
    # the field does not apply.
    frame = db.Column(db.Integer, nullable=True)
    start = db.Column(db.Integer, nullable=True)
    end = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    reagent = db.relationship("Reagent", back_populates="sequences")
    features = db.relationship(
        "SequenceFeatureRecord",
        back_populates="sequence",
        cascade="all, delete-orphan",
        order_by="SequenceFeatureRecord.start, SequenceFeatureRecord.id",
    )

    def __repr__(self) -> str:
        """Return a human readable representation of this sequence record."""
        return f"<Sequence id={self.id} reagent_id={self.reagent_id} type={self.sequence_type}>"

    def to_dict(self) -> dict:
        """Serialize this sequence record to a JSON compatible dictionary.

        :return: dictionary with the sequence fields; the length is derived
            from the stored sequence. Datetimes are ISO-8601 formatted strings.
        :failure: none.
        """
        return {
            "id": self.id,
            "reagent_id": self.reagent_id,
            "sequence_type": self.sequence_type,
            "role": self.role,
            "sequence": self.sequence,
            "length": len(self.sequence or ""),
            "frame": self.frame,
            "start": self.start,
            "end": self.end,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
