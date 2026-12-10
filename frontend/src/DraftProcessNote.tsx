import { draftProcessNote } from "./draftProcess";
import type { DraftProcess } from "./types";

export function DraftProcessNote({ evidence }: { evidence: DraftProcess }) {
  const { heading, detail, caveat } = draftProcessNote(evidence);
  return (
    <div className="process-assessment">
      <h3>{heading}</h3>
      <p>{detail}</p>
      <p>{caveat}</p>
    </div>
  );
}
