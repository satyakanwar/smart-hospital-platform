"""Identity and Access service: sign-in, tokens, roles and access audit."""
import logging

from fastapi import FastAPI
from sqlalchemy import select

from sh_common.app import create_app
from sh_common.db import Database

from . import security
from .api import auth, users
from .config import settings
from .models import User

log = logging.getLogger(__name__)
db = Database(settings.database_url, settings.db_pool_size, settings.db_max_overflow)


async def _startup(app: FastAPI) -> None:
    async with db.sessionmaker() as session:
        await security.load_signing_key(session)
        # The service validates its own tokens (for /me and admin routes) with its public key.
        settings.jwt_public_key = security.public_pem()
        if settings.bootstrap_admin_username and settings.bootstrap_admin_password:
            exists = (await session.execute(select(User).where(User.role == "admin"))).first()
            if not exists:
                session.add(User(username=settings.bootstrap_admin_username.lower(),
                                 password_hash=security.hash_password(settings.bootstrap_admin_password),
                                 role="admin", display_name="Platform Administrator"))
                await session.commit()
                log.info("identity.bootstrap_admin_created")


app = create_app(settings=settings, title="Identity and Access Service",
                 description="Sign-in, RS256 tokens, JWKS, roles and access audit.", db=db,
                 routers=[auth.router, users.router], on_startup=[_startup])
