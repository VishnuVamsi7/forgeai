// Step 1 — idea: project creation + the StreakU one-click sample.
// Renders state; the flow itself lives in main.js actions.
export const STREAKU_IDEA = "StreakU, a habit tracker that keeps daily "
  + "streaks alive with friends and gentle reminders";

export function mountIdea(el, actions) {
  el.innerHTML = `
    <label for="idea">Your product idea (2 lines is enough)</label>
    <textarea id="idea" rows="3" placeholder="e.g. ${STREAKU_IDEA}"></textarea>
    <div class="row">
      <button id="sampleBtn" type="button">Try the StreakU sample</button>
      <button id="startBtn" type="button" class="primary">Create project &amp; start the factory</button>
    </div>
    <p class="muted">The factory runs: PM writes a PRD → you approve → Designer
    draws the screens → you approve → codegen + gate run → you approve the SHIP.</p>`;
  el.querySelector("#sampleBtn").addEventListener("click", () => {
    el.querySelector("#idea").value = STREAKU_IDEA;
  });
  el.querySelector("#startBtn").addEventListener("click", async () => {
    const idea = el.querySelector("#idea").value.trim();
    if (idea.length < 3) {
      actions.setStatus("Type an idea first (or try the StreakU sample).", true);
      return;
    }
    await actions.createAndStart(idea);
  });
}
