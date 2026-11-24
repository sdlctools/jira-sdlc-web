import type { GalleryModule } from "../../../gallery/types";
import WithState from "../../../gallery/WithState";
import SwitchField, { type SwitchFieldProps } from "./SwitchField";

const live = (props: Partial<SwitchFieldProps>, initial = true) => (
  <WithState initial={initial}>
    {(checked, setChecked) => (
      <SwitchField label="Email me a summary" checked={checked} onChange={setChecked} testId="gallery-switch" {...props} />
    )}
  </WithState>
);

const gallery: GalleryModule = {
  section: "forms",
  title: "SwitchField",
  demos: [
    { name: "Medium, plain", render: () => live({ label: "Eval bar" }) },
    { name: "Small, plain (a panel or a toolbar)", render: () => live({ size: "small", label: "Sync" }) },
    {
      name: "Medium, with a help caption",
      render: () =>
        live({ label: "Show the activity log", help: "The latest changes above the tabs. Off keeps the panel to the details alone." }, false),
    },
    {
      name: "Small, with a help caption",
      render: () => live({ size: "small", label: "Required fields", help: "Mark the fields a form must have filled." }),
    },
    {
      name: "Its test id on the switch around the input (testIdOn: control) — looks the same",
      render: () => live({ size: "small", label: "Sync", testIdOn: "control" }),
    },
    { name: "Disabled", render: () => live({ disabled: true, label: "Threads", help: "Fixed at 1 in this build." }) },
  ],
};

export default gallery;
