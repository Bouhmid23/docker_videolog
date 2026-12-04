import { createTheme, ScrollArea, type MantineColorsTuple } from "@mantine/core";

const videologCyan: MantineColorsTuple = [
  "#e6f7ff",
  "#cceeff",
  "#99dcff",
  "#66cbff",
  "#38bbff",
  "#18abf8",
  "#0f95dc",
  "#0a77b3",
  "#065a8a",
  "#043d61",
];

const videologDark: MantineColorsTuple = [
  "#eef2f6",
  "#c6cfd9",
  "#98a3b0",
  "#6c7887",
  "#3e4957",
  "#232b35",
  "#151a21",
  "#0f1318",
  "#090b0e",
  "#050608",
];

export const videologTheme = createTheme({
  primaryColor: "cyan",
  primaryShade: 5,
  colors: {
    cyan: videologCyan,
    dark: videologDark,
  },
  fontFamily: '"Montserrat", system-ui, -apple-system, "Segoe UI", sans-serif',
  headings: {
    fontFamily: '"TradeGothicBold", "Montserrat", sans-serif',
    fontWeight: "700",
  },
  defaultRadius: "md",
  components: {
    Paper: {
      defaultProps: {
        radius: 14,
      },
    },
    Card: {
      defaultProps: {
        radius: 14,
      },
    },
    Button: {
      defaultProps: {
        radius: 10,
      },
    },
    TextInput: {
      defaultProps: {
        radius: 10,
      },
    },
    Select: {
      defaultProps: {
        radius: 10,
        nothingFoundMessage: "Aucun résultat",
        checkIconPosition: "right",
        comboboxProps: { transitionProps: { transition: "pop", duration: 120 }, shadow: "md" },
      },
    },
    MultiSelect: {
      defaultProps: {
        radius: 10,
        size: "md",
        maxDropdownHeight: 280,
        comboboxProps: {
          transitionProps: { transition: "pop", duration: 120 },
          shadow: "lg",
          radius: 12,
          zIndex: 1000,
        },
      },
      styles: {
        input: { minHeight: 46, paddingTop: 5, paddingBottom: 5 },
        pill: {
          backgroundColor: "rgba(24, 171, 248, 0.14)",
          color: "#b8e6ff",
          border: "1px solid rgba(24, 171, 248, 0.35)",
          borderRadius: 999,
          fontWeight: 500,
          height: 28,
          paddingInline: 12,
        },
        option: { borderRadius: 8, padding: "9px 12px" },
        dropdown: { padding: 6 },
      },
    },
    Modal: {
      defaultProps: {
        radius: 18,
        centered: true,
        padding: "xl",
        scrollAreaComponent: ScrollArea.Autosize,
        overlayProps: { backgroundOpacity: 0.6, blur: 6 },
        transitionProps: { transition: "pop", duration: 160 },
      },
      styles: {
        title: { fontFamily: '"TradeGothicBold", "Montserrat", sans-serif', fontSize: 22, letterSpacing: 0.3 },
        header: { paddingBottom: 8 },
        body: { paddingTop: 8 },
      },
      // Tailles agrandies : les modales existantes gardent leur nom de taille, mais s'affichent plus larges.
      vars: (_theme: unknown, props: { size?: unknown }) => {
        const widths: Record<string, string> = {
          xs: "560px",
          sm: "680px",
          md: "820px",
          lg: "980px",
          xl: "1160px",
        };
        const size = String(props.size ?? "md");
        return { root: { "--modal-size": `min(94vw, ${widths[size] ?? size})` } };
      },
    },
    Menu: {
      defaultProps: {
        radius: 10,
        transitionProps: { transition: "pop-top-right", duration: 120 },
      },
    },
    Tooltip: {
      defaultProps: {
        openDelay: 300,
      },
    },
    Badge: {
      defaultProps: {
        radius: "xl",
      },
      styles: {
        root: { maxWidth: "none", flexShrink: 0 },
        label: { overflow: "visible", textOverflow: "clip" },
      },
    },
  },
});

