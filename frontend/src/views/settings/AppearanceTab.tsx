import Box from "@mui/material/Box";
import FormControl from "@mui/material/FormControl";
import FormControlLabel from "@mui/material/FormControlLabel";
import FormLabel from "@mui/material/FormLabel";
import Paper from "@mui/material/Paper";
import Radio from "@mui/material/Radio";
import RadioGroup from "@mui/material/RadioGroup";
import Stack from "@mui/material/Stack";
import ToggleButton from "@mui/material/ToggleButton";
import ToggleButtonGroup from "@mui/material/ToggleButtonGroup";
import Typography from "@mui/material/Typography";
import { useColorScheme, type PaletteOptions } from "@mui/material/styles";
import { useTranslation } from "react-i18next";

import { themes } from "../../design-system/themes";
import LanguageSwitch from "../../theme/LanguageSwitch";
import { useThemeChoice } from "../../theme/themeChoice";

/** A colour out of a palette's options, which may be a colour or an object. */
const colorOf = (value: unknown): string | undefined => {
  if (typeof value === "string") return value;
  if (value !== null && typeof value === "object" && "main" in value) {
    return typeof value.main === "string" ? value.main : undefined;
  }
  return undefined;
};

/** One scheme of a theme in miniature: its page, a paper card, a line of text and its primary. */
function SchemePreview({ palette }: { palette: PaletteOptions }) {
  const page = palette.background?.default;
  const paper = palette.background?.paper;
  return (
    <Box
      aria-hidden="true"
      sx={{
        width: 56,
        height: 40,
        p: 0.5,
        borderRadius: 0.5,
        border: "1px solid",
        borderColor: "divider",
        bgcolor: page,
        display: "grid",
        alignContent: "start",
        gap: 0.5,
      }}
    >
      <Box sx={{ height: 6, width: "70%", borderRadius: 0.25, bgcolor: palette.text?.primary }} />
      <Box sx={{ height: 14, borderRadius: 0.25, bgcolor: paper, display: "flex", alignItems: "center", px: 0.5 }}>
        <Box sx={{ height: 6, width: 18, borderRadius: 0.25, bgcolor: colorOf(palette.primary) }} />
      </Box>
    </Box>
  );
}

/**
 * **Settings → Appearance** (`/settings/appearance`): the theme, picked from
 * the registry with each shown in miniature (its light and dark schemes);
 * the colour mode, with "system", which the header's switch does not offer;
 * and the language. Each applies at once and is remembered on this device:
 * the theme by `theme/themeChoice.ts`, the mode by MUI, the language by
 * `i18n.ts`.
 */
export default function AppearanceTab() {
  const { t } = useTranslation();
  const { themeId, setThemeId } = useThemeChoice();
  const { mode, setMode } = useColorScheme();

  return (
    <Paper variant="outlined" data-testid="appearance-tab" sx={{ p: 3 }}>
      <Stack spacing={3}>
        <Typography variant="body2" sx={{ color: "text.secondary" }}>
          {t("settings.appearance.intro")}
        </Typography>

        <FormControl component="fieldset">
          <FormLabel component="legend" sx={{ mb: 1 }}>
            {t("settings.appearance.theme")}
          </FormLabel>
          <RadioGroup value={themeId} onChange={(_event, next) => setThemeId(next)} sx={{ gap: 1 }}>
            {themes.map((theme) => (
              <FormControlLabel
                key={theme.id}
                value={theme.id}
                data-testid={`appearance-theme-${theme.id}`}
                sx={{
                  mx: 0,
                  p: 1,
                  gap: 1,
                  borderRadius: 1,
                  border: "1px solid",
                  borderColor: theme.id === themeId ? "primary.main" : "divider",
                }}
                control={<Radio size="small" />}
                label={
                  <Box sx={{ display: "flex", alignItems: "center", gap: 1.5, flexWrap: "wrap" }}>
                    <Typography variant="body2" sx={{ fontWeight: 600, minWidth: 120 }}>
                      {t(theme.labelKey)}
                    </Typography>
                    <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>
                      <SchemePreview palette={theme.light} />
                      <SchemePreview palette={theme.dark} />
                    </Box>
                  </Box>
                }
              />
            ))}
          </RadioGroup>
        </FormControl>

        <FormControl sx={{ alignItems: "flex-start" }}>
          <FormLabel id="settings-color-mode" sx={{ mb: 1 }}>
            {t("settings.appearance.colorMode")}
          </FormLabel>
          <ToggleButtonGroup
            exclusive
            size="small"
            value={mode ?? null}
            onChange={(_, value: "light" | "dark" | "system" | null) => {
              if (value !== null) setMode(value);
            }}
            aria-labelledby="settings-color-mode"
          >
            <ToggleButton value="light">{t("settings.appearance.light")}</ToggleButton>
            <ToggleButton value="dark">{t("settings.appearance.dark")}</ToggleButton>
            <ToggleButton value="system">{t("settings.appearance.system")}</ToggleButton>
          </ToggleButtonGroup>
          <Typography variant="caption" sx={{ color: "text.secondary", mt: 1 }}>
            {t("settings.appearance.modeNote")}
          </Typography>
        </FormControl>

        <FormControl sx={{ alignItems: "flex-start" }}>
          <FormLabel sx={{ mb: 1 }}>{t("settings.appearance.language")}</FormLabel>
          <LanguageSwitch />
        </FormControl>
      </Stack>
    </Paper>
  );
}
