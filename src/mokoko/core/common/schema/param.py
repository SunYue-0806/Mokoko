from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field, field_validator, model_validator


class ParamType(Enum):
    String = "string"
    Boolean = "boolean"
    Integer = "integer"
    Number = "number"
    Array = "array"
    Object = "object"


class Param(BaseModel):
    name: str = Field(..., description="Parameter name")
    description: str = Field(..., description="Parameter description")
    type: ParamType = Field(..., description="Parameter type")
    required: bool = Field(..., description="Whether the parameter is required")
    default: Optional[Any] = Field(None, description="Default value")
    
    items: Optional["Param"] = Field(
        None,
        description="[ONLY for Array] Type definition of array elements"
    )
    properties: Optional[list["Param"]] = Field(
        None,
        description="[ONLY for Object] Property list of the object"
    )
    
    @model_validator(mode='after')
    def validate_type_specific_fields(self) -> 'Param':
        if self.type == ParamType.Array:
            if self.items is None:
                raise ValueError(
                    f"Param '{self.name}': Array type requires 'items' field"
                )
            if self.properties is not None:
                raise ValueError(
                    f"Param '{self.name}': Array type should not have 'properties' field"
                )
        
        elif self.type == ParamType.Object:
            if self.properties is None:
                raise ValueError(
                    f"Param '{self.name}': Object type requires 'properties' field"
                )
            if self.items is not None:
                raise ValueError(
                    f"Param '{self.name}': Object type should not have 'items' field"
                )
        
        else:
            # Simple types: String, Boolean, Integer, Number
            if self.items is not None:
                raise ValueError(
                    f"Param '{self.name}': {self.type.value} type should not have 'items' field"
                )
            if self.properties is not None:
                raise ValueError(
                    f"Param '{self.name}': {self.type.value} type should not have 'properties' field"
                )
        
        return self
    
    # Factory methods for better readability and ease of use
    
    @classmethod
    def string(
        cls,
        name: str,
        description: str,
        required: bool,
        default: Optional[str] = None
    ) -> "Param":
        """Create a string type parameter"""
        return cls(
            name=name,
            description=description,
            type=ParamType.String,
            required=required,
            default=default
        )
    
    @classmethod
    def boolean(
        cls,
        name: str,
        description: str,
        required: bool,
        default: Optional[bool] = None
    ) -> "Param":
        return cls(
            name=name,
            description=description,
            type=ParamType.Boolean,
            required=required,
            default=default
        )
    
    @classmethod
    def integer(
        cls,
        name: str,
        description: str,
        required: bool,
        default: Optional[int] = None
    ) -> "Param":
        return cls(
            name=name,
            description=description,
            type=ParamType.Integer,
            required=required,
            default=default
        )
    
    @classmethod
    def number(
        cls,
        name: str,
        description: str,
        required: bool,
        default: Optional[float] = None
    ) -> "Param":
        return cls(
            name=name,
            description=description,
            type=ParamType.Number,
            required=required,
            default=default
        )
    
    @classmethod
    def array(
        cls,
        name: str,
        description: str,
        required: bool,
        items: "Param",
        default: Optional[list] = None
    ) -> "Param":
        return cls(
            name=name,
            description=description,
            type=ParamType.Array,
            required=required,
            items=items,
            default=default
        )
    
    @classmethod
    def object(
        cls,
        name: str,
        description: str,
        required: bool,
        properties: list["Param"],
        default: Optional[dict] = None
    ) -> "Param":
        return cls(
            name=name,
            description=description,
            type=ParamType.Object,
            required=required,
            properties=properties,
            default=default
        )
