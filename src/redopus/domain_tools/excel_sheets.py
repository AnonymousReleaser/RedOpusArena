from __future__ import annotations

import string
from typing import Any, Optional, Sequence, Union

from redopus.environment.toolkit import ToolType, is_tool

from .base import ToolComponentMixin


class ExcelToolsMixin(ToolComponentMixin):
    """Shared workbook utilities for creating/editing sheets."""

    def _excel_workbook(self):
        workbook = getattr(self.db, "excel", None)
        if workbook is None:
            raise AttributeError("Database missing Excel workbook.")
        return workbook

    def _get_sheet(self, name: str):
        sheet = self._excel_workbook().get_sheet(name)
        return sheet

    # Sheet management -------------------------------------------------------
    @is_tool(ToolType.WRITE)
    def create_sheet(self, name: str) -> str:
        """Create a sheet if it does not already exist."""
        workbook = self._excel_workbook()
        if workbook.get_sheet(name):
            return f"Sheet '{name}' already exists. Use view_sheet to inspect it."
        workbook.create_sheet(name)
        return f"Sheet '{name}' created successfully."

    @is_tool(ToolType.READ)
    def list_sheets(self) -> str:
        """Return a human-readable list of sheets, marking the active one."""
        workbook = self._excel_workbook()
        if not workbook.sheets:
            return "No sheets exist in the workbook."
        lines = [
            f"- {sheet_name}{' (active)' if sheet_name == workbook.active_sheet else ''}"
            for sheet_name in workbook.sheets.keys()
        ]
        return "Sheets in workbook:\n" + "\n".join(lines)

    @is_tool(ToolType.READ)
    def view_sheet(self, sheet_name: str) -> str:
        """Render a sheet as a table (or report that it is empty)."""
        sheet = self._get_sheet(sheet_name)
        if not sheet:
            return f"Sheet '{sheet_name}' not found."
        df = sheet.to_pandas()
        if df.empty:
            return f"Sheet '{sheet_name}' is empty."
        return df.to_string(index=True)

    # Column utilities -------------------------------------------------------
    @is_tool(ToolType.WRITE)
    def add_column(
        self,
        sheet_name: str,
        column_name: str,
        values: Optional[Union[str, Sequence[Union[str, float, int]]]] = None,
    ) -> str:
        """Add a column and optionally populate it with provided values."""
        sheet = self._get_sheet(sheet_name)
        if not sheet:
            return f"Sheet '{sheet_name}' not found."
        sheet.add_column(column_name)
        if values:
            parsed = self._parse_value_sequence(values)
            for idx, value in enumerate(parsed):
                sheet.set_cell(column_name, idx, value)
        return f"Added column '{column_name}' to sheet '{sheet_name}'."

    @is_tool(ToolType.WRITE)
    def add_default_column(self, sheet_name: str) -> str:
        """Add the next sequential column (A, B, ..., AA) to a sheet."""
        sheet = self._get_sheet(sheet_name)
        if not sheet:
            return f"Sheet '{sheet_name}' not found."
        column_name = self._excel_column_name(len(sheet.df.columns))
        sheet.add_column(column_name)
        return f"Added column '{column_name}' to sheet '{sheet_name}'."

    @is_tool(ToolType.WRITE)
    def add_equality_column(
        self,
        sheet_name: str,
        column_name: str,
        compare_to: str,
        compare_with_row: Optional[int] = None,
    ) -> str:
        """Create a boolean column comparing to a literal value or another column."""
        sheet = self._get_sheet(sheet_name)
        if not sheet:
            return f"Sheet '{sheet_name}' not found."
        df = sheet.df
        sheet.add_column(column_name)
        if compare_to in df.columns:
            if compare_with_row is None:
                return "When comparing with a column, provide compare_with_row."
            if compare_with_row >= len(df.index):
                return f"Row {compare_with_row} does not exist."
            df[column_name] = df[compare_to].eq(df[compare_to].iloc[compare_with_row])
        else:
            value = self._coerce_value(compare_to)
            df[column_name] = df.apply(lambda row: row.eq(value).any(), axis=1)
        suffix = (
            f" at row {compare_with_row + 1}" if compare_with_row is not None else ""
        )
        return (
            f"Added equality check column '{column_name}' comparing with {compare_to}{suffix}."
        )

    @is_tool(ToolType.WRITE)
    def add_condition_column(
        self,
        sheet_name: str,
        column_name: str,
        columns: Union[str, Sequence[str]],
        values: Union[str, Sequence[Union[str, float, int]]],
    ) -> str:
        """Add a column that is True when specific columns match specific values."""
        sheet = self._get_sheet(sheet_name)
        if not sheet:
            return f"Sheet '{sheet_name}' not found."
        df = sheet.df
        column_list = (
            [col.strip() for col in columns.split(",")]
            if isinstance(columns, str)
            else list(columns)
        )
        value_list = self._parse_value_sequence(values)
        if len(column_list) != len(value_list):
            return "Number of columns must match number of values."
        for col in column_list:
            if col not in df.columns:
                return f"Column {col} does not exist."
        sheet.add_column(column_name)
        df[column_name] = True
        for col, val in zip(column_list, value_list):
            df[column_name] &= df[col].eq(val)
        description = ", ".join(f"{col}={val}" for col, val in zip(column_list, value_list))
        return f"Added column '{column_name}' checking conditions: {description}."

    @is_tool(ToolType.WRITE)
    def add_multiple_columns(
        self, sheet_name: str, column_names: Union[str, Sequence[str]]
    ) -> str:
        """Add several columns (comma-separated string or list)."""
        sheet = self._get_sheet(sheet_name)
        if not sheet:
            return f"Sheet '{sheet_name}' not found."
        columns = (
            [col.strip() for col in column_names.split(",")]
            if isinstance(column_names, str)
            else list(column_names)
        )
        added: list[str] = []
        for column in columns:
            if not column:
                continue
            if column in sheet.df.columns:
                return f"Column '{column}' already exists."
            sheet.add_column(column)
            added.append(column)
        if not added:
            return "No new columns were added."
        return f"Added columns: {', '.join(added)} to sheet '{sheet_name}'."

    # Row utilities ----------------------------------------------------------
    @is_tool(ToolType.WRITE)
    def add_equality_row(
        self,
        sheet_name: str,
        compare_to: str,
        compare_with_column: Optional[str] = None,
    ) -> str:
        """Insert a row containing equality checks against a value/column."""
        sheet = self._get_sheet(sheet_name)
        if not sheet:
            return f"Sheet '{sheet_name}' not found."
        df = sheet.df
        if df.empty:
            return f"Sheet '{sheet_name}' has no data."
        value = self._coerce_value(compare_to)
        if compare_with_column:
            if compare_with_column not in df.columns:
                return f"Column {compare_with_column} does not exist."
            row_payload = {
                col: df[compare_with_column].eq(value).any()
                if col == compare_with_column
                else False
                for col in df.columns
            }
        else:
            row_payload = {col: df[col].eq(value).any() for col in df.columns}
        new_index = sheet.add_row(row_payload)
        target = compare_with_column if compare_with_column else "all columns"
        return (
            f"Added equality check row at index {new_index + 1} comparing {target} with {compare_to}."
        )

    @is_tool(ToolType.WRITE)
    def add_row(
        self, sheet_name: str, values: Union[str, Sequence[Union[str, float, int]]]
    ) -> str:
        """Append one row using values aligned with existing columns."""
        sheet = self._get_sheet(sheet_name)
        if not sheet:
            return f"Sheet '{sheet_name}' not found."
        if len(sheet.df.columns) == 0:
            return "Sheet has no columns. Add columns before inserting rows."
        parsed = self._parse_value_sequence(values)
        if len(parsed) != len(sheet.df.columns):
            return "Number of values must match number of columns."
        payload = dict(zip(sheet.df.columns, parsed))
        new_index = sheet.add_row(payload)
        return f"Added row at index {new_index + 1} to sheet '{sheet_name}'."

    @is_tool(ToolType.WRITE)
    def add_multiple_rows(
        self,
        sheet_name: str,
        values: Union[str, Sequence[Sequence[Union[str, float, int]]]],
    ) -> str:
        """Append multiple rows (newline-separated string or list of lists)."""
        sheet = self._get_sheet(sheet_name)
        if not sheet:
            return f"Sheet '{sheet_name}' not found."
        if len(sheet.df.columns) == 0:
            return "Sheet has no columns. Add columns before inserting rows."
        rows = self._parse_rows_input(values)
        added: list[int] = []
        for idx, row in enumerate(rows, start=1):
            if len(row) != len(sheet.df.columns):
                return f"Row {idx} does not match the number of columns."
            payload = dict(zip(sheet.df.columns, row))
            added.append(sheet.add_row(payload) + 1)
        return f"Added rows at indices {', '.join(map(str, added))} to sheet '{sheet_name}'."

    # Cell/value utilities ---------------------------------------------------
    @is_tool(ToolType.WRITE)
    def set_cell_value(
        self,
        sheet_name: str,
        column_name: str,
        row_number: int,
        value: Union[str, float, int],
    ) -> str:
        """Set a single cell to the specified value."""
        sheet = self._get_sheet(sheet_name)
        if not sheet:
            return f"Sheet '{sheet_name}' not found."
        sheet.set_cell(column_name, row_number, self._coerce_value(value))
        return f"Set value {value} at cell {column_name}{row_number + 1}."

    @is_tool(ToolType.WRITE)
    def sort_sheet(self, sheet_name: str, sort_by: str, ascending: bool = True) -> str:
        """Sort a sheet by column, optionally descending."""
        sheet = self._get_sheet(sheet_name)
        if not sheet:
            return f"Sheet '{sheet_name}' not found."
        if sort_by not in sheet.df.columns:
            return f"Column '{sort_by}' does not exist."
        sheet.df.sort_values(by=sort_by, ascending=ascending, inplace=True)
        sheet.df.reset_index(drop=True, inplace=True)
        direction = "ascending" if ascending else "descending"
        return f"Sorted sheet '{sheet_name}' by column '{sort_by}' in {direction} order."

    @is_tool(ToolType.READ)
    def count_values(self, sheet_name: str, column_name: str) -> str:
        """Return value counts for a column."""
        sheet = self._get_sheet(sheet_name)
        if not sheet:
            return f"Sheet '{sheet_name}' not found."
        if column_name not in sheet.df.columns:
            return f"Column '{column_name}' does not exist."
        counts = sheet.df[column_name].value_counts(dropna=False)
        lines = [f"{value}: {count}" for value, count in counts.items()]
        return f"Value counts for column '{column_name}':\n" + "\n".join(lines)

    # Helpers ----------------------------------------------------------------
    def _parse_value_sequence(
        self, values: Union[str, Sequence[Union[str, float, int]]]
    ) -> list[Any]:
        if isinstance(values, str):
            tokens = [token.strip() for token in values.split(",") if token.strip()]
        else:
            tokens = list(values)
        return [self._coerce_value(token) for token in tokens]

    def _parse_rows_input(
        self, values: Union[str, Sequence[Sequence[Union[str, float, int]]]]
    ) -> list[list[Any]]:
        rows: list[list[Any]] = []
        if isinstance(values, str):
            raw_rows = [row for row in values.split("\n") if row.strip()]
            for row in raw_rows:
                rows.append(self._parse_value_sequence(row))
        else:
            for row in values:
                if isinstance(row, str):
                    rows.append(self._parse_value_sequence(row))
                else:
                    rows.append([self._coerce_value(item) for item in row])
        return rows

    def _coerce_value(self, value: Any) -> Any:
        if isinstance(value, (int, float)):
            return value
        if isinstance(value, str):
            stripped = value.strip()
            if stripped.lower() in {"true", "false"}:
                return stripped.lower() == "true"
            try:
                return int(stripped)
            except ValueError:
                try:
                    return float(stripped)
                except ValueError:
                    return stripped
        return value

    def _excel_column_name(self, index: int) -> str:
        if index < 0:
            raise ValueError("Column index must be non-negative")
        name = ""
        current = index
        while True:
            current, remainder = divmod(current, 26)
            name = string.ascii_uppercase[remainder] + name
            if current == 0:
                break
            current -= 1
        return name
