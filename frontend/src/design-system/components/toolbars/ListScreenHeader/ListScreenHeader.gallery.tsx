import Button from "@mui/material/Button";
import AddRoundedIcon from "@mui/icons-material/AddRounded";
import CreateNewFolderOutlinedIcon from "@mui/icons-material/CreateNewFolderOutlined";

import type { GalleryModule } from "../../../gallery/types";
import { SearchField } from "../../forms";
import { BackButton, Breadcrumbs } from "../../navigation";
import IconAction from "../IconAction/IconAction";
import ListScreenHeader from "./ListScreenHeader";

const noop = () => {};

const gallery: GalleryModule = {
  section: "toolbars",
  title: "ListScreenHeader",
  demos: [
    {
      name: "Title and count, one action",
      render: () => (
        <ListScreenHeader
          title="Archive"
          count="12 collections"
          actions={
            <IconAction label="New folder" onClick={noop} testId="gallery-header-new-folder">
              <CreateNewFolderOutlinedIcon fontSize="small" />
            </IconAction>
          }
          testId="gallery-header"
        />
      ),
    },
    {
      name: "With back — a name the reader typed, cut short",
      render: () => (
        <ListScreenHeader
          back={<BackButton label="Back to the archive" onClick={noop} testId="gallery-header-back" />}
          title="Northwind — every order placed for the northern warehouses, 2019 to 2026"
          titleDir="auto"
          count="3 of 2,636 orders"
          actions={
            <Button size="small" variant="outlined" startIcon={<AddRoundedIcon />}>
              Add orders
            </Button>
          }
          testId="gallery-header-back-demo"
        />
      ),
    },
    {
      name: "Wrapping actions, with a second row",
      render: () => (
        <ListScreenHeader
          title="Saved reports"
          count="48 documents"
          wrap
          actions={
            <>
              <Button size="small" variant="contained">
                New report
              </Button>
              <Button size="small">New folder</Button>
            </>
          }
          testId="gallery-header-wrap"
        >
          <SearchField value="" onChange={noop} placeholder="Filter by name" clearLabel="Clear" testId="gallery-header-search" />
        </ListScreenHeader>
      ),
    },
    {
      name: "A trail in the title's place, its current crumb the heading",
      render: () => (
        <ListScreenHeader
          heading={
            <Breadcrumbs
              ariaLabel="Folders"
              crumbs={[
                { id: "root", label: "Projects", onClick: noop },
                { id: "projects", label: "Projects", onClick: noop },
                { id: "website", label: "Website, every page a visitor meets", onClick: noop },
              ]}
              current="Landing page — the hero, the pricing table, the sign-up form and every variant tested since 2020"
              currentComponent="h1"
              testId="gallery-header-trail"
            />
          }
          count="12 cases"
          wrap
          actions={
            <Button size="small" variant="contained" startIcon={<AddRoundedIcon />}>
              New case
            </Button>
          }
          testId="gallery-header-trail-demo"
        />
      ),
    },
  ],
};

export default gallery;
