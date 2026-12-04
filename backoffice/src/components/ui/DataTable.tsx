import { useMemo, useState, type ReactNode } from "react";
import { Box, Button, Checkbox, Group, Menu, Pagination, Table, Text, TextInput, UnstyledButton } from "@mantine/core";
import {
  flexRender,
  getCoreRowModel,
  getFilteredRowModel,
  getPaginationRowModel,
  getSortedRowModel,
  useReactTable,
  type ColumnDef,
  type SortingState,
  type VisibilityState,
} from "@tanstack/react-table";
import { ArrowDown, ArrowUp, ArrowUpDown, Columns3, Search } from "lucide-react";

type Props<T> = {
  data: T[];
  columns: ColumnDef<T, unknown>[];
  onRowClick?: (row: T) => void;
  pageSize?: number;
  searchPlaceholder?: string;
  initialSorting?: SortingState;
  minWidth?: number;
  /** Éléments (filtres…) placés dans la barre du haut, à côté de la recherche. */
  toolbar?: ReactNode;
};

/** Tableau Videolog : tri par colonne, recherche, colonnes affichables, pagination. */
export function DataTable<T>({
  data,
  columns,
  onRowClick,
  pageSize = 15,
  searchPlaceholder,
  initialSorting = [],
  minWidth = 640,
  toolbar,
}: Props<T>) {
  const [sorting, setSorting] = useState<SortingState>(initialSorting);
  const [globalFilter, setGlobalFilter] = useState("");
  const [columnVisibility, setColumnVisibility] = useState<VisibilityState>({});

  const table = useReactTable({
    data,
    columns,
    state: { sorting, globalFilter, columnVisibility },
    onSortingChange: setSorting,
    onGlobalFilterChange: setGlobalFilter,
    onColumnVisibilityChange: setColumnVisibility,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
    getFilteredRowModel: getFilteredRowModel(),
    getPaginationRowModel: getPaginationRowModel(),
    initialState: { pagination: { pageSize } },
    globalFilterFn: (row, _id, value) => {
      const needle = String(value).toLowerCase();
      return row.getAllCells().some((c) => String(c.getValue() ?? "").toLowerCase().includes(needle));
    },
  });

  const hideable = useMemo(() => table.getAllLeafColumns().filter((c) => c.getCanHide()), [table]);
  const total = table.getFilteredRowModel().rows.length;
  const pageCount = table.getPageCount();

  return (
    <Box>
      <Group justify="space-between" p="sm" gap="sm" wrap="wrap">
        <Group gap="xs" wrap="wrap">
          {searchPlaceholder && (
            <TextInput
              size="xs"
              w={220}
              placeholder={searchPlaceholder}
              aria-label={searchPlaceholder}
              leftSection={<Search size={14} aria-hidden />}
              value={globalFilter}
              onChange={(e) => setGlobalFilter(e.currentTarget.value)}
            />
          )}
          {toolbar}
        </Group>
        <Menu shadow="md" closeOnItemClick={false} position="bottom-end">
          <Menu.Target>
            <Button size="xs" variant="default" leftSection={<Columns3 size={14} aria-hidden />}>
              Colonnes
            </Button>
          </Menu.Target>
          <Menu.Dropdown>
            {hideable.map((col) => (
              <Menu.Item key={col.id} component="div">
                <Checkbox
                  size="xs"
                  checked={col.getIsVisible()}
                  onChange={col.getToggleVisibilityHandler()}
                  label={typeof col.columnDef.header === "string" ? col.columnDef.header : col.id}
                />
              </Menu.Item>
            ))}
          </Menu.Dropdown>
        </Menu>
      </Group>

      <Table.ScrollContainer minWidth={minWidth}>
        <Table striped highlightOnHover className="vl-dt">
          <Table.Thead>
            {table.getHeaderGroups().map((hg) => (
              <Table.Tr key={hg.id}>
                {hg.headers.map((h) => {
                  const sorted = h.column.getIsSorted();
                  const canSort = h.column.getCanSort();
                  return (
                    <Table.Th
                      key={h.id}
                      className={h.column.id === "actions" ? "vl-dt-sticky" : undefined}
                      aria-sort={sorted === "asc" ? "ascending" : sorted === "desc" ? "descending" : "none"}
                    >
                      {h.isPlaceholder ? null : canSort ? (
                        <UnstyledButton
                          onClick={h.column.getToggleSortingHandler()}
                          style={{ display: "inline-flex", alignItems: "center", gap: 4, font: "inherit", fontWeight: 600 }}
                        >
                          {flexRender(h.column.columnDef.header, h.getContext())}
                          {sorted === "asc" ? (
                            <ArrowUp size={13} aria-hidden />
                          ) : sorted === "desc" ? (
                            <ArrowDown size={13} aria-hidden />
                          ) : (
                            <ArrowUpDown size={13} aria-hidden style={{ opacity: 0.4 }} />
                          )}
                        </UnstyledButton>
                      ) : (
                        flexRender(h.column.columnDef.header, h.getContext())
                      )}
                    </Table.Th>
                  );
                })}
              </Table.Tr>
            ))}
          </Table.Thead>
          <Table.Tbody>
            {table.getRowModel().rows.map((row) => (
              <Table.Tr
                key={row.id}
                style={onRowClick ? { cursor: "pointer" } : undefined}
                onClick={onRowClick ? () => onRowClick(row.original) : undefined}
              >
                {row.getVisibleCells().map((cell) => (
                  <Table.Td key={cell.id} className={cell.column.id === "actions" ? "vl-dt-sticky" : undefined}>{flexRender(cell.column.columnDef.cell, cell.getContext())}</Table.Td>
                ))}
              </Table.Tr>
            ))}
            {total === 0 && (
              <Table.Tr>
                <Table.Td colSpan={table.getVisibleLeafColumns().length}>
                  <Text size="sm" c="dimmed" ta="center" py="md">
                    Aucun résultat
                  </Text>
                </Table.Td>
              </Table.Tr>
            )}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>

      {total > 0 && (
        <Group justify="space-between" p="sm" style={{ borderTop: "1px solid var(--vl-line)" }}>
          <Text size="xs" c="dimmed">
            {total} résultat{total > 1 ? "s" : ""}
            {pageCount > 1 && ` · page ${table.getState().pagination.pageIndex + 1} sur ${pageCount}`}
          </Text>
          {pageCount > 1 && (
            <Pagination
              size="sm"
              total={pageCount}
              value={table.getState().pagination.pageIndex + 1}
              onChange={(p) => table.setPageIndex(p - 1)}
            />
          )}
        </Group>
      )}
    </Box>
  );
}
