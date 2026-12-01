"""Import every module's models so ``Base.metadata`` is complete (Alembic, tests).

Add one import line per new module.
"""

from app.core.db import Base
from app.modules.ai import models as ai_models
from app.modules.clients import models as clients_models
from app.modules.comms import models as comms_models
from app.modules.dedupe import models as dedupe_models
from app.modules.files import models as files_models
from app.modules.governance import models as governance_models
from app.modules.hiring import models as hiring_models
from app.modules.identity import models as identity_models
from app.modules.notifications import models as notifications_models
from app.modules.pipeline import models as pipeline_models
from app.modules.requirements import models as requirements_models
from app.modules.sourcing import models as sourcing_models
from app.modules.talent import models as talent_models
from app.modules.taxonomy import models as taxonomy_models

__all__ = [
    "Base", "ai_models", "clients_models", "comms_models", "dedupe_models", "files_models", "governance_models",
    "hiring_models",
    "identity_models", "notifications_models",
    "pipeline_models", "requirements_models", "sourcing_models", "talent_models", "taxonomy_models",
]
