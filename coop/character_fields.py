"""Stable native skill-reward order, preserving the seven-field legacy prefix.

The extension comes from Qoder's absorption-lifecycle source census. Old
profiles keep seven observations; absence must never restore as zero.
"""
LEGACY_SKILL_GLOBALS = (351, 353, 354, 355, 356, 357, 358)
SKILL_GLOBALS = LEGACY_SKILL_GLOBALS + (362, 363, 364, 365, 366, 367, 368)
SKILL_FIELD_COUNTS = (len(LEGACY_SKILL_GLOBALS), len(SKILL_GLOBALS))
