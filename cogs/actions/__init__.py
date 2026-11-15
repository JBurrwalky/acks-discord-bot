"""The work behind each command, shared by the slash commands and the clickable panels.

Each action takes an interaction (for storage and permissions) plus an already-found character or animal, changes
and saves it, and returns the message to show. Permission checks happen when the character is found
(`resolve_character(..., write=True)`), so callers must do that first.
"""
