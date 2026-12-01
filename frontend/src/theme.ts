import { createTheme, type MantineColorsTuple, Notification } from "@mantine/core";

// LeadIC navy: calm, high-contrast, suited to dense data screens.
const leadic: MantineColorsTuple = [
  "#eef3fb", "#dbe3f2", "#b3c5e5", "#89a5d8", "#668acd", "#5079c7",
  "#4370c5", "#355fae", "#2c549c", "#1f478a",
];

export const theme = createTheme({
  primaryColor: "leadic",
  primaryShade: { light: 7, dark: 5 },
  colors: { leadic },
  fontFamily: '"Segoe UI", system-ui, -apple-system, Roboto, "Helvetica Neue", Arial, sans-serif',
  headings: { fontWeight: "600" },
  defaultRadius: "md",
  cursorType: "pointer",
  components: {
    // Screen readers need a name for the close button of every pop-up message.
    Notification: Notification.extend({ defaultProps: { closeButtonProps: { "aria-label": "Close message" } } }),
  },
});
