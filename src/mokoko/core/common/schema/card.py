import uuid

from pydantic import BaseModel, Field


class BaseCard(BaseModel):
    id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    name: str = Field(default='')
    description: str = Field(default='')

    def tool_info(self):
        ...

    def to_str(self):
        return f'id={self.id},name={self.name}'