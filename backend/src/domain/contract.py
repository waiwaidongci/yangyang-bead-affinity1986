"""Input contract for 珠饰色卡代表色选取."""
from pydantic import BaseModel, ConfigDict, Field


SLUG = 'yangyang-bead-affinity'
TITLE = '珠饰色卡代表色选取'
METHOD = '近邻传播聚类'
TEAM = '小洄珠饰工作室材料档案组，管理五套供货色卡'
WORKFLOW = '来料工将散珠与留样并放入量测槽，逐个录入饱和强度和两组反射比例。平均色在库存里往往没有对应实珠，人工选代表有偏差，新色还会被强行贴在旧卡。'
DOWNSTREAM = '向摄影和来料验收岗交接可取用的代表珠编号、留样覆盖误差和需建新色卡的珠子。'
RESOURCE = 'bead-swatch-measurements'
SAMPLE_FILE = 'bead-supplier-card-g4.csv'
MIN_ROWS = 35


PRIMARY_OUTPUT = 'exemplar_id'


class Observation(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False, strict=True)
    id: str = Field(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9._-]+$")
    chroma: float = Field(ge=0, le=100)
    red_green_ratio: float = Field(ge=0.1, le=4)
    blue_green_ratio: float = Field(ge=0.1, le=4)


class Parameters(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)
    preference_rank: float = Field(0.15, ge=0.08, le=0.35)


def normalize(rows):
    identifiers = {row["id"] for row in rows}
    if len(identifiers) != len(rows):
        raise ValueError("Observation IDs must be unique within a batch.")
    return rows
