"""Import every module's models so ``Base.metadata`` is complete (Alembic, tests).

Add one import line per new module.
"""

from app.core.db import Base
from app.modules.identity import models as identity_models

__all__ = ["Base", "identity_models"]
