from __future__ import annotations

from typing import Optional

import pandas as pd
from pydantic import BaseModel, Field


class ExcelSheet(BaseModel):
    name: str
    df: pd.DataFrame = Field(default_factory=lambda: pd.DataFrame())

    model_config = {"arbitrary_types_allowed": True}

    def add_column(self, column_name: str) -> None:
        if column_name not in self.df.columns:
            self.df[column_name] = pd.Series(dtype=object)

    def add_row(self, values: Optional[dict[str, object]] = None) -> int:
        values = values or {}
        for col in values.keys():
            if col not in self.df.columns:
                self.add_column(col)
        new_row = pd.Series(pd.NA, index=self.df.columns, dtype=object)
        for col, val in values.items():
            new_row[col] = val
        next_row = len(self.df.index)
        self.df.loc[next_row] = new_row
        return next_row

    def set_cell(
        self, column: str, row: int, value: object, formula: Optional[str] = None
    ) -> None:
        if column not in self.df.columns:
            self.add_column(column)
        if row not in self.df.index:
            self.df.loc[row] = pd.Series(pd.NA, index=self.df.columns, dtype=object)
        self.df.at[row, column] = value

    def to_pandas(self) -> pd.DataFrame:
        return self.df.copy()


class Excel(BaseModel):
    sheets: dict[str, ExcelSheet] = Field(default_factory=dict)
    active_sheet: Optional[str] = None

    def create_sheet(self, name: str) -> ExcelSheet:
        if name in self.sheets:
            return self.sheets[name]
        sheet = ExcelSheet(name=name)
        self.sheets[name] = sheet
        if self.active_sheet is None:
            self.active_sheet = name
        return sheet

    def get_sheet(self, name: str) -> Optional[ExcelSheet]:
        return self.sheets.get(name)

    def set_active_sheet(self, name: str) -> None:
        if name in self.sheets:
            self.active_sheet = name


__all__ = ["ExcelSheet", "Excel"]
