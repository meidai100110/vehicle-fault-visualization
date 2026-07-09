from pydantic import BaseModel
from typing import Any, List

class Resp(BaseModel):
    code: int = 0
    msg: str = "ok"
    data: Any = None

class ErrorTypeItem(BaseModel):
    name: str
    value: int

class TrendData(BaseModel):
    dates: List[str]
    counts: List[int]

class VehicleRankItem(BaseModel):
    vehicle_id: str
    count: int

class Summary(BaseModel):
    total: int
    vehicle_count: int
    type_count: int
