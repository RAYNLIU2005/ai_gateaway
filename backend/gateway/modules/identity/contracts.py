from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class DirectoryUser:
    entry_uuid: str
    username: str


@dataclass(frozen=True, slots=True)
class Admin:
    id: str
    username: str
    role: str
    csrf_token: str = field(repr=False)


@dataclass(frozen=True)
class Principal:
    employee: str
    authorization: str
    client: str
    account: str
    name: str
    department: str
    version: int
