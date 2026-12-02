import { createTheme, type MantineColorsTuple, Notification } from "@mantine/core";

// LeadIC brand, from the company logo: green #039B44 and charcoal #363636.
// Filled buttons and links use shade 7 (#027D37), which keeps white text above 4.5:1 contrast.
const leadic: MantineColorsTuple = [
  "#e7f6ed", "#cdeedb", "#9ddcb7", "#6acb92", "#41bd73", "#22b05e",
  "#039b44", "#027d37", "#026a2f", "#015526",
];
const charcoal: MantineColorsTuple = [
  "#f4f4f4", "#e6e6e6", "#cccccc", "#b0b0b0", "#8f8f8f", "#6e6e6e",
  "#4f4f4f", "#363636", "#2b2b2b", "#1f1f1f",
];

export const theme = createTheme({
  primaryColor: "leadic",
  primaryShade: { light: 7, dark: 5 },
  colors: { leadic, charcoal },
  black: "#2b2b2b",
  fontFamily: '"Segoe UI", system-ui, -apple-system, Roboto, "Helvetica Neue", Arial, sans-serif',
  headings: { fontWeight: "600" },
  defaultRadius: "md",
  cursorType: "pointer",
  components: {
    // Screen readers need a name for the close button of every pop-up message.
    Notification: Notification.extend({ defaultProps: { closeButtonProps: { "aria-label": "Close message" } } }),
  },
});
