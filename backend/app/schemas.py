from pydantic import BaseModel, ConfigDict, Field


class Input(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class SubjectInput(Input):
    name: str = Field(min_length=1, max_length=80)
    note: str = Field(default="", max_length=500)


class AccountInput(Input):
    subject_id: int = Field(gt=0, le=2**63-1)
    platform: str = Field(min_length=1, max_length=40)
    handle: str = Field(min_length=1, max_length=120)
    nickname: str = Field(default="", max_length=80)


class Record(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    created_at: str
    updated_at: str


class SubjectView(SubjectInput, Record):
    pass


class AccountView(AccountInput, Record):
    pass

