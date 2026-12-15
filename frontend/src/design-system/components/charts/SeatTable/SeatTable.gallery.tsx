import type { GalleryModule } from "../../../gallery/types";
import WithState from "../../../gallery/WithState";
import { AnchoredMenu } from "../../menus";
import SeatTable, { type SeatTableSeat } from "./SeatTable";

const seat = (id: string, role: string, occupant: SeatTableSeat["occupant"]): SeatTableSeat => ({
  id,
  role,
  occupant,
  emptyLabel: "built-in default",
  label: `${role}: ${occupant?.name ?? "empty"}. Choose who sits here`,
});

const FOUR: SeatTableSeat[] = [
  seat("assigner", "Assigner", { name: "opus-high", mark: "Op", slot: 0 }),
  seat("executor", "Executor", { name: "opus-high", mark: "Op", slot: 0 }),
  seat("reviewer", "Reviewer", { name: "sonnet-high", mark: "So", slot: 1 }),
  seat("qa", "QA", null),
];
const PEOPLE = [
  { name: "opus-high", mark: "Op", slot: 0 },
  { name: "sonnet-high", mark: "So", slot: 1 },
  { name: "fable-medium", mark: "Fa", slot: 2 },
];

const gallery: GalleryModule = {
  section: "charts",
  title: "SeatTable",
  demos: [
    {
      name: "Seats to pick (click a seat)",
      render: () => (
        <WithState initial={{ seats: FOUR, open: null as { id: string; anchor: HTMLElement } | null }}>
          {(state, set) => (
            <>
              <SeatTable
                title="acme"
                label="Team acme"
                badge="Default"
                seats={state.seats}
                expandedSeat={state.open?.id ?? null}
                onSeatSelect={(id, anchor) => set((s) => ({ ...s, open: { id, anchor } }))}
                testId="gallery-seat-table-pick"
              />
              <AnchoredMenu
                anchorEl={state.open?.anchor ?? null}
                onClose={() => set((s) => ({ ...s, open: null }))}
                entries={[null, ...PEOPLE].map((who) => ({
                  id: who?.name ?? "empty",
                  label: who?.name ?? "Leave it empty",
                  // The seat as the menu opened: the menu closes (open: null) before the entry runs.
                  onClick: ((seatId) => () => set((s) => ({ ...s, seats: s.seats.map((one) => (one.id === seatId ? { ...one, occupant: who } : one)) })))(state.open?.id),
                }))}
                testId="gallery-seat-table-menu"
              />
            </>
          )}
        </WithState>
      ),
    },
    { name: "Read only", render: () => <SeatTable title="acme" label="Team acme" seats={FOUR} testId="gallery-seat-table-read" /> },
    {
      name: "Every seat empty",
      render: () => (
        <SeatTable title="beta" label="Team beta" seats={FOUR.map((one) => ({ ...one, occupant: null }))} onSeatSelect={() => {}} testId="gallery-seat-table-empty" />
      ),
    },
    {
      name: "Six seats, a long name",
      render: () => (
        <SeatTable
          title="a-team-with-a-rather-long-name-40-chars"
          label="Six seats"
          seats={[...FOUR, seat("pentester", "Pentester", PEOPLE[2]), seat("writer", "Writer", null)]}
          onSeatSelect={() => {}}
          testId="gallery-seat-table-six"
        />
      ),
    },
    {
      name: "Hebrew title, two seats",
      render: () => (
        <SeatTable title="צוות אלפא" label="צוות אלפא" badge="ברירת מחדל" seats={FOUR.slice(1, 3)} testId="gallery-seat-table-he" />
      ),
    },
    { name: "Disabled", render: () => <SeatTable title="acme" label="Team acme" seats={FOUR} onSeatSelect={() => {}} disabled testId="gallery-seat-table-disabled" /> },
  ],
};

export default gallery;
