import type { GalleryModule } from "../../../gallery/types";
import type { PatternSectionId } from "../../sections";
import CommitGraph from "./CommitGraph";
import type { GraphCommit } from "./layout";

const c = (sha: string, parents: string[], subject: string, refs: string[] = []): GraphCommit => ({
  id: `${sha}0000000000`, sha, parents: parents.map((p) => `${p}0000000000`), refs, subject, author: "Ada", date: "2026-11-19T12:00:00Z",
});

/* A small merge workflow: two features into develop, develop into main. */
const SMALL = [
  c("a91f2c0", ["5be01d3", "77c3e10"], "Merge branch 'develop'", ["main"]),
  c("77c3e10", ["0d4e8a1", "c2f9b77"], "Merge branch 'feature/search' into develop"),
  c("c2f9b77", ["e81a0c2"], "Search: rank by title first"),
  c("e81a0c2", ["0d4e8a1"], "Search: an index of titles"),
  c("0d4e8a1", ["5be01d3", "41aa9d0"], "Merge branch 'feature/login' into develop"),
  c("41aa9d0", ["5be01d3"], "Login form"),
  c("5be01d3", [], "Initial commit"),
];

const MANY = Array.from({ length: 6 }, (_, i) => i).flatMap((i) => [
  c(`m${i}000000`.slice(0, 7), [i === 5 ? "root000" : `m${i + 1}000000`.slice(0, 7), `t${i}000000`.slice(0, 7)], `Merge branch 'feature/part-${i}'`),
  c(`t${i}000000`.slice(0, 7), [i === 5 ? "root000" : `m${i + 1}000000`.slice(0, 7)], `Part ${i}`),
]).concat([c("root000", [], "Start")]);

const HEBREW = [
  c("b0b0b01", ["a0a0a01", "c0c0c01"], "Merge branch 'feature/he'"),
  c("c0c0c01", ["a0a0a01"], "תיקון כותרת העמוד"),
  c("a0a0a01", [], "התחלה"),
];

const words = { label: "Commits", hint: "Up and down arrows, Home and End move the selection.", lanesLabel: "Branches", emptyLabel: "No commits.", trunkLabel: "main" };

const gallery: GalleryModule<PatternSectionId> = {
  section: "graphs",
  title: "CommitGraph",
  demos: [
    {
      name: "Two features into develop, develop into main, with details",
      render: () => (
        <CommitGraph commits={SMALL} title="Demo repository" caption="7 commits" height={320}
          details={(commit) => `${commit.id} · ${commit.author} · ${commit.date}`} testId="gallery-commit-graph" {...words} />
      ),
    },
    {
      name: "Six branches over four lanes",
      render: () => <CommitGraph commits={MANY} maxLanes={4} height={360} testId="gallery-commit-graph-many" {...words} />,
    },
    {
      name: "Hebrew subjects",
      render: () => <CommitGraph commits={HEBREW} height={160} testId="gallery-commit-graph-he" {...words} />,
    },
    {
      name: "Empty",
      render: () => <CommitGraph commits={[]} testId="gallery-commit-graph-empty" {...words} />,
    },
  ],
};

export default gallery;
