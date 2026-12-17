from app import models  # noqa: F401  - registers this service's tables
from sh_common import models as platform_models  # noqa: F401  - outbox, processed_events, audit_log
from sh_common.db import Base
from sh_common.migrations import run

run(Base.metadata)
