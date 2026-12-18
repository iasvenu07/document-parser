"""Versioned response contract. Coordinates are [left, top, right, bottom]."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, model_validator

Box = tuple[float, float, float, float]
Score = Annotated[float, Field(ge=0, le=1)]
Kind = Literal["heading", "paragraph", "list_item", "caption", "table", "figure", "unparsed"]
Source = Literal["native", "ocr", "mixed", "raster", "vector", "docx"]
Format = Literal["pdf", "docx", "png", "jpeg"]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Page(Model):
    number: int = Field(ge=1)
    width: float = Field(gt=0)
    height: float = Field(gt=0)
    unit: Literal["pt", "px"]
    geometry: Literal["source", "estimated_flow"] = "source"


class Span(Model):
    row: int = Field(ge=0)
    column: int = Field(ge=0)
    row_span: int = Field(default=1, ge=1)
    column_span: int = Field(default=1, ge=1)


class Table(Model):
    rows: list[list[str | None]]
    spans: list[Span] = Field(default_factory=list)
    unassigned_text: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def rectangular(self):
        if not self.rows or not self.rows[0] or len({len(r) for r in self.rows}) != 1:
            raise ValueError("Expected a nonempty rectangular grid")
        for span in self.spans:
            if span.row + span.row_span > len(self.rows) or span.column + span.column_span > len(
                self.rows[0]
            ):
                raise ValueError("A merged cell lies outside the table")
        return self


class Quality(Model):
    ocr_confidence: Score | None = None
    table_method: Literal["pdf_grid", "raster_grid", "alignment", "docx_grid"] | None = None
    filled_fraction: Score | None = None
    flags: list[str] = Field(default_factory=list)


class Element(Model):
    _heading_size: float | None = PrivateAttr(default=None)
    id: str
    type: Kind
    content: str | Table
    page: int = Field(ge=1)
    bbox: Box
    source: Source
    parent_section: str | None = None
    level: int | None = None
    list_id: str | None = None
    asset_id: str | None = None
    caption_id: str | None = None
    target_id: str | None = None
    anchor: str | None = None
    quality: Quality = Field(default_factory=Quality)

    @model_validator(mode="after")
    def valid_element(self):
        x, y, right, bottom = self.bbox
        if x >= right or y >= bottom:
            raise ValueError("Expected a positive-area bounding box")
        if (self.type == "table") != isinstance(self.content, Table):
            raise ValueError("Only table elements carry a grid")
        if self.type == "figure" and not self.asset_id:
            raise ValueError("Figures require an asset")
        if self.type == "heading" and not self.level:
            raise ValueError("Headings require a level")
        return self


class Asset(Model):
    id: str
    media_type: Literal[
        "image/png", "application/vnd.openxmlformats-officedocument.drawingml.chart+xml"
    ]
    data_base64: str
    alt_text: str


class Document(Model):
    schema_version: Literal["1.0"] = "1.0"
    format: Format
    pages: list[Page]
    elements: list[Element]
    assets: list[Asset]
    warnings: list[str] = Field(default_factory=list)


class ErrorDetail(Model):
    code: str
    message: str


class ErrorResponse(Model):
    error: ErrorDetail
