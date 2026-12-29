"""Adds the finished AI review to the report comment."""
import os

from gate import update_block

update_block(os.environ["GITHUB_REPOSITORY"], int(os.environ["PR_NUMBER"]), "ai", os.environ["AI_TEXT"])
