import FolderOutlinedIcon from "@mui/icons-material/FolderOutlined";
import InboxOutlinedIcon from "@mui/icons-material/InboxOutlined";

import type { GalleryModule } from "../../../gallery/types";
import WithState from "../../../gallery/WithState";
import PickerList, { type PickerItem } from "./PickerList";

const folder = <FolderOutlinedIcon fontSize="small" />;

const TREE: PickerItem[] = [
  { id: null, label: "Unfiled", icon: <InboxOutlinedIcon fontSize="small" /> },
  { id: "projects", label: "Projects", icon: folder },
  { id: "website", label: "Website", depth: 1, icon: folder },
  { id: "landing", label: "Landing page", depth: 2, icon: folder },
  { id: "archive", label: "Archive", icon: folder },
  { id: "y2025", label: "2025", depth: 1, icon: folder },
];

const gallery: GalleryModule = {
  section: "lists",
  title: "PickerList",
  demos: [
    {
      name: "A folder tree, indented by depth",
      render: () => (
        <WithState initial={"website" as string | null | undefined}>
          {(value, setValue) => <PickerList items={TREE} value={value} onChange={setValue} ariaLabel="Folder" testId="gallery-picker" />}
        </WithState>
      ),
    },
    {
      name: "Framed and scrolling, one row disabled (a folder's own subtree)",
      render: () => (
        <WithState initial={undefined as string | null | undefined}>
          {(value, setValue) => (
            <PickerList
              items={TREE.map((item) => (item.id === "landing" ? { ...item, disabled: true } : item))}
              value={value}
              onChange={setValue}
              ariaLabel="Move to"
              maxHeight={140}
              testId="gallery-picker-framed"
            />
          )}
        </WithState>
      ),
    },
  ],
};

export default gallery;
