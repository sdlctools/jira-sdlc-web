import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";

import type { GalleryModule } from "../../../gallery/types";
import WithState from "../../../gallery/WithState";
import ToastStack, { type ToastItem, type ToastSeverity } from "./ToastStack";

const SEVERITIES: ToastSeverity[] = ["info", "success", "warning", "error"];

const toast = (n: number, duration: number | null): ToastItem => {
  const severity = SEVERITIES[n % SEVERITIES.length];
  return {
    key: `t${n}`, severity, duration,
    content: (
      <Stack sx={{ gap: 0.5 }}>
        <Typography variant="subtitle2">Toast {n}</Typography>
        <Typography variant="body2">A {severity} toast; hover it to hold its timer.</Typography>
      </Stack>
    ),
  };
};

const demo = (duration: number | null) => () => (
  <WithState initial={{ items: [] as ToastItem[], next: 1 }}>
    {({ items, next }, set) => (
      <>
        <Button variant="outlined" onClick={() => set({ items: [...items, toast(next, duration)], next: next + 1 })} data-testid="gallery-toast-add">Add a toast</Button>
        <ToastStack items={items} onDismiss={(key) => set((s) => ({ ...s, items: s.items.filter((x) => x.key !== key) }))} closeLabel="Close" label="Notifications" testId="gallery-toasts" />
      </>
    )}
  </WithState>
);

const gallery: GalleryModule = {
  section: "feedback",
  title: "ToastStack",
  demos: [
    { name: "Piled up, gone after 5 s each (30 s by default)", render: demo(5000) },
    { name: "Until dismissed", render: demo(null) },
  ],
};

export default gallery;
