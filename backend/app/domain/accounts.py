from typing import Annotated

from fastapi_users.password import PasswordHelper
from pydantic import BaseModel, ConfigDict, StringConstraints

passwords = PasswordHelper()
Account = Annotated[
    str, StringConstraints(strip_whitespace=True, to_lower=True, pattern=r"^[a-zA-Z0-9_.@-]{1,64}$")
]
Password = Annotated[str, StringConstraints(min_length=12, max_length=128)]


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account: Account
    password: Password
