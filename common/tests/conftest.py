import os

import pytest

from sh_common.config import BaseServiceSettings, set_settings
from sh_common.testing import keypair, recreate_database

os.environ.setdefault("ENVIRONMENT", "test")


@pytest.fixture(autouse=True)
def settings():
    s = BaseServiceSettings(environment="test", service_name="common-tests", jwt_public_key=keypair()[1],
                            patient_ref_hmac_key="unit-test-key", messaging_backend="none")
    set_settings(s)
    return s


@pytest.fixture(scope="session")
def broker_url() -> str:
    return recreate_database("sh_common_broker_test")
