import { useTranslation } from "react-i18next";
import Typography from "@mui/material/Typography";

type Props = {
  /** The server's reason this app doesn't act here (a row's `read_only`): "" shows nothing. */
  reason: string;
  /** The words, when not the row's hint ("this instance's copy: act on it from the main app"). */
  text?: string;
  testId: string;
};

/**
 * **Why a row's actions are off on an instance** (JSW-29): an instance's app acts only on its own worktree, so the
 * other rows keep their actions, disabled, with this under them; the server's own reason is its tooltip.
 */
export default function InstanceCopyHint({ reason, text, testId }: Props) {
  const { t } = useTranslation();
  if (reason === "") return null;
  return (
    <Typography variant="body2" sx={{ color: "text.secondary" }} title={reason} data-testid={testId}>
      {text ?? t("instanceGuard.hint")}
    </Typography>
  );
}
