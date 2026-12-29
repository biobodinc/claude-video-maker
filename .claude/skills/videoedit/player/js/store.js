/** The cut being worked on: every change can be undone, and is saved a moment after it is made. */
import { Conflict } from "./backend.js";
import { toast } from "./dom.js";

const SAVE_AFTER = 350, RETRY_AFTER = 3000;

export class CutStore extends EventTarget {
  constructor(desk, state) {
    super();
    Object.assign(this, { desk, cuts: state.cuts, joins: state.joins, now: pick(state.cuts), past: [], future: [], unsaved: false, saving: null });
  }

  get clips() { return this.now.clips; }
  get flags() { return this.now.flags; }
  get spelling() { return this.now.spelling; }

  /** `next` holds only what changes: clips, flags or spelling. */
  change(next) {
    this.past.push(this.now);
    this.future = [];
    this.set({ ...this.now, ...next });
  }

  undo() { this.step(this.past, this.future); }
  redo() { this.step(this.future, this.past); }

  step(from, to) {
    if (!from.length) return;
    to.push(this.now);
    this.set(from.pop());
  }

  set(now) {
    this.now = now;
    this.unsaved = true;
    this.tell("change");
    this.saveSoon(SAVE_AFTER);
  }

  saveSoon(delay) {
    clearTimeout(this.timer);
    this.tell("saving");
    this.timer = setTimeout(() => this.save(), delay);
  }

  async save() {
    if (this.saving || !this.unsaved) return this.saving;
    const sent = this.now;
    this.unsaved = false;
    this.saving = this.desk.saveCut({ base: this.cuts.version, ...sent });
    try {
      const { cuts, joins } = await this.saving;
      Object.assign(this, { cuts, joins, problem: "" });
      this.tell("saved");
    } catch (error) {
      this.unsaved = true;
      if (error instanceof Conflict) await this.takeTheirs();
      else {
        this.problem = `Not saved yet: ${error.message}`;
        this.tell("trouble");
        this.timer = setTimeout(() => this.save(), RETRY_AFTER);
      }
    } finally {
      this.saving = null;
    }
    if (this.unsaved && !this.problem) await this.save();
  }

  /** Someone else (usually Claude) saved first. Show theirs, and keep this version one undo away. */
  async takeTheirs() {
    const { cuts, joins } = await this.desk.state();
    this.adopt(cuts, joins);
    toast("The cut changed while you were editing. Press Undo to go back to your version.");
  }

  adopt(cuts, joins) {
    const theirs = pick(cuts);
    if (JSON.stringify(theirs) !== JSON.stringify(this.now)) this.past.push(this.now);
    Object.assign(this, { cuts, joins, now: theirs, unsaved: false, problem: "" });
    this.tell("change");
    this.tell("saved");
  }

  async approve(undo = false) {
    clearTimeout(this.timer);
    await this.save();
    const { approved } = await this.desk.approve("cut", this.cuts.version, undo);
    this.cuts.approved = approved;
    this.tell("saved");
  }

  tell(what) {
    this.dispatchEvent(new Event(what));
  }
}

const pick = ({ clips, flags, spelling = {} }) => ({ clips, flags, spelling });
