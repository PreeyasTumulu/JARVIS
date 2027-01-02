// The page of Jarvis: its notch works on this page, and the log is about your visit.
// Nothing is sent or stored anywhere. Without this script the page is complete, only still.
(() => {
  "use strict";
  const $ = (selector) => document.querySelector(selector);
  const all = (selector) => [...document.querySelectorAll(selector)];
  const root = document.documentElement;
  const calm = matchMedia("(prefers-reduced-motion: reduce)");
  const notch = $(".notch"), label = $("#label"), text = $("#text");
  const answers = $("#answers"), left = $("#left"), rows = $("#rows");

  // The orb (src/jarvis/notch/orb.py, docs/ORB.md): 96 dots on a sphere, three orbits, or a ring.
  const DOTS = 96, TURN = 2 * Math.PI, GOLDEN = Math.PI * (3 - Math.sqrt(5)), TILT = 0.42;
  const LOOKS = {
    idle: [[1, 0, 0], [150, 160, 200], 0.35, 0.72],
    listening: [[1, 0, 0], [98, 214, 255], 0.9, 0.7],
    thinking: [[0, 1, 0], [176, 152, 255], 0.6, 0.9],
    tool: [[0, 1, 0], [92, 225, 190], 1.4, 0.9],
    confirm: [[0, 0, 1], [255, 190, 92], 0.5, 0.84],
    speaking: [[1, 0, 0], [120, 235, 170], 0.7, 0.76],
    done: [[1, 0, 0], [120, 235, 170], 0.35, 0.72],
    error: [[1, 0, 0], [255, 112, 112], 0.2, 0.72],
  };
  const SPHERE = Array.from({ length: DOTS }, (_, i) => {
    const y = 1 - (2 * (i + 0.5)) / DOTS, r = Math.sqrt(1 - y * y), a = i * GOLDEN;
    return [Math.cos(a) * r, y, Math.sin(a) * r];
  });
  const SPEEDS = [2.6, -2.1, 3.1];
  const canvas = $("#orb"), pen = canvas.getContext("2d");
  const orb = { state: "idle", weights: [1, 0, 0], color: [150, 160, 200], spin: 0.35, size: 0.72, t: 0, angle: 0 };
  let last = 0, drawing = false;

  const near = (now, target, dt, speed) => target + (now - target) * Math.exp(-speed * dt);

  function dots() {
    const [sphere, orbits, ring] = orb.weights, t = orb.t, found = [];
    const ca = Math.cos(orb.angle), sa = Math.sin(orb.angle), ct = Math.cos(TILT), st = Math.sin(TILT);
    for (let i = 0; i < DOTS; i++) {
      let [x, y, z] = SPHERE[i], fade = 1;
      [x, z] = [x * ca + z * sa, z * ca - x * sa];
      const wave = orb.state === "speaking" ? 1 + 0.08 * Math.sin(t * 7 - y * 4) : 1;
      [y, z] = [y * ct - z * st, y * st + z * ct];
      x *= wave * sphere; y *= wave * sphere; z *= sphere;
      const track = i % 3, place = Math.floor(i / 3) / (DOTS / 3), way = Math.sign(SPEEDS[track]);
      const a = t * SPEEDS[track] - place * TURN * 0.8 * way, lean = (track * TURN) / 6;
      const ox = Math.cos(a), oy = -Math.sin(a) * Math.sin(0.36), oz = Math.sin(a) * Math.cos(0.36);
      x += (ox * Math.cos(lean) - oy * Math.sin(lean)) * orbits;
      y += (ox * Math.sin(lean) + oy * Math.cos(lean)) * orbits;
      z += oz * orbits;
      fade -= orbits * 0.85 * place;
      const b = (i / DOTS) * TURN, r = 0.94 + 0.06 * Math.sin(t * 3);
      x += Math.cos(b) * r * ring; y += Math.sin(b) * r * ring;
      if (i % 4) fade -= ring;
      let depth = Math.min(1, Math.max(0, (z + 1) / 2));
      depth += (0.75 - depth) * ring;
      fade = Math.max(0, fade);
      const floor = 0.16 + 0.24 * orbits;
      found.push([z, x * orb.size, y * orb.size, 0.016 + 0.03 * depth * (0.55 + 0.45 * fade), (floor + (1 - floor) * depth) * fade]);
    }
    return found.sort((one, two) => one[0] - two[0]);
  }

  function draw(now) {
    const dt = Math.min(0.1, (now - last) / 1000 || 0.016);
    last = now;
    const [weights, color, spin, size] = LOOKS[orb.state], still = calm.matches;
    orb.weights = orb.weights.map((one, i) => (still ? weights[i] : near(one, weights[i], dt, 7)));
    orb.color = orb.color.map((one, i) => (still ? color[i] : near(one, color[i], dt, 8)));
    orb.size = still ? size : near(orb.size, size, dt, 7);
    orb.spin = near(orb.spin, spin, dt, 6);
    if (!still) { orb.t += dt; orb.angle = (orb.angle + orb.spin * dt) % TURN; }
    const half = canvas.width / 2;
    pen.clearRect(0, 0, canvas.width, canvas.height);
    for (const [, x, y, r, alpha] of dots()) {
      pen.fillStyle = `rgb(${orb.color.map(Math.round).join(" ")} / ${alpha.toFixed(3)})`;
      pen.beginPath();
      pen.arc(half + x * half, half + y * half, r * canvas.width, 0, TURN);
      pen.fill();
    }
    const seen = !notch.classList.contains("shut") && !document.hidden;
    if (seen && !still) requestAnimationFrame(draw);
    else drawing = false;
  }

  function wake() {
    if (drawing) return;
    drawing = true;
    last = 0;
    requestAnimationFrame(draw);
  }

  // The panel
  let turn = 0;
  let shutting = 0;

  const wait = (ms) => new Promise((done) => setTimeout(done, ms));

  function show(state, name, words) {
    clearTimeout(shutting);
    orb.state = state;
    const color = LOOKS[state][1].join(" ");
    notch.style.setProperty("--mood", `rgb(${color})`);
    notch.style.setProperty("--glow", state === "idle" ? "transparent" : `rgb(${color} / .28)`);
    label.textContent = name;
    text.textContent = words;
    answers.replaceChildren();
    left.className = "left";
    for (const move of left.getAnimations()) move.cancel();
    notch.classList.remove("shut");
    wake();
  }

  function rest(after) {
    clearTimeout(shutting);
    shutting = setTimeout(() => {
      if (scrollY < innerHeight * 0.5) show("idle", "Jarvis", HELLO);
      else notch.classList.add("shut");
    }, after);
  }

  const ANSWER_MS = 20000;
  const SILENCE = ["No answer is a no.", "Asked you, no answer came"];

  /** Buttons in the panel; resolves with the one that was pressed, "" when something else came, and
      "late" when nobody answered. */
  function ask(question, name, choices) {
    const mine = turn;
    show("confirm", name, question);
    return new Promise((answer) => {
      for (const [words, kind] of choices) {
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = words;
        button.className = kind;
        if (kind === "hold") hold(button, () => answer(words));
        else button.addEventListener("click", () => answer(words));
        answers.append(button);
      }
      const asked = Date.now();
      const look = setInterval(() => {
        const late = Date.now() - asked > ANSWER_MS;
        if (mine === turn && !late && answers.children.length) return;
        clearInterval(look);
        answer(mine === turn ? "late" : "");
      }, 100);
    });
  }

  /** A button that counts once it was held for a second, with a finger, the mouse, or a key. */
  function hold(button, full) {
    let timer = 0;
    const begin = () => {
      if (timer) return;
      button.classList.add("held");
      timer = setTimeout(full, 1000);
    };
    const end = () => { clearTimeout(timer); timer = 0; button.classList.remove("held"); };
    button.addEventListener("pointerdown", begin);
    for (const name of ["pointerup", "pointerleave", "pointercancel", "blur", "keyup"]) button.addEventListener(name, end);
    button.addEventListener("keydown", (event) => {
      if (event.key === " " || event.key === "Enter") { event.preventDefault(); begin(); }
    });
    button.addEventListener("contextmenu", (event) => event.preventDefault());
  }

  // The log
  const time = () => new Date().toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });

  function note(said, happened) {
    const row = document.createElement("tr");
    for (const cell of [time(), said, happened, "Nothing"]) {
      const box = document.createElement("td");
      box.textContent = cell;
      row.append(box);
    }
    row.className = "new";
    rows.prepend(row);
    while (rows.children.length > 7) rows.lastElementChild.remove();
  }

  // What it can do here
  const HELLO = "Pick a sentence and watch.";
  const theme = () => (root.dataset.theme === "dark" ? "dark" : "light");
  let undo = null;

  function setTheme(name) {
    if (name === "dark") root.dataset.theme = "dark";
    else delete root.dataset.theme;
    for (const word of all("[data-theme-word]")) word.textContent = name === "dark" ? "light" : "dark";
  }

  const doing = {
    async dark() {
      const before = theme(), now = before === "dark" ? "light" : "dark";
      setTheme(now);
      undo = () => { setTheme(before); return `Back to ${before} mode.`; };
      return [`The page is ${now} now.`, "Done"];
    },
    async undo() {
      if (!undo) return ["There is nothing to take back yet.", "Nothing to undo"];
      const said = undo();
      undo = null;
      return [said, "Undone"];
    },
    async sum() { return ["432", "Worked it out, without a model"]; },
    async message() {
      const answer = await ask("Send \u201cI am late\u201d to Ravi?", "Is that right?", [["Yes, send it", "first"], ["No", ""]]);
      if (!answer) return null;
      if (answer === "late") return SILENCE;
      if (answer === "No") return ["Then I won\u2019t.", "Asked you, you said no"];
      return ["On your PC it would be sent now. This is only a page.", "Asked you, you said yes"];
    },
    async delete() {
      const answer = await ask("Delete the folder \u201cold notes\u201d?", "This cannot be undone", [["Hold to delete", "hold"], ["No", ""]]);
      if (!answer) return null;
      if (answer === "late") return SILENCE;
      if (answer === "No") return ["Then it stays.", "Asked you, you said no"];
      return ["Gone, if there had been one on this page.", "Asked you, you held the button"];
    },
    async timer() {
      const mine = turn;
      for (let rest = 10; rest > 0; rest--) {
        if (rest === 10) {
          show("tool", "Timer", "10 seconds");
          left.style.setProperty("--for", "10s");
          left.className = "left full";
          void left.offsetWidth;
          left.className = "left runs";
        }
        text.textContent = rest === 1 ? "1 second" : `${rest} seconds`;
        await wait(1000);
        if (mine !== turn) return null;
      }
      return ["Your ten seconds are over.", "Rang after ten seconds"];
    },
    async down() {
      const from = scrollY;
      scrollBy({ top: innerHeight * 0.8, behavior: calm.matches ? "auto" : "smooth" });
      undo = () => { scrollTo({ top: from, behavior: calm.matches ? "auto" : "smooth" }); return "Back up."; };
      return ["Further down.", "Done"];
    },
  };

  let visited = false;

  async function say(what, words) {
    const mine = ++turn;
    if (!visited) { visited = true; rows.replaceChildren(); }
    show("listening", "You", words);
    await wait(650);
    if (mine !== turn) return note(words, "Stopped, you said something else");
    show("thinking", "Jarvis", words);
    await wait(450);
    const result = mine === turn ? await doing[what]() : null;
    if (!result || mine !== turn) return note(words, "Stopped, you said something else");
    const [answer, happened] = result;
    note(words, happened);
    show("speaking", "Jarvis", answer);
    await wait(1400);
    if (mine !== turn) return undefined;
    orb.state = "done";
    return rest(2600);
  }

  for (const button of all("[data-say]")) {
    button.addEventListener("click", () => {
      say(button.dataset.say, button.textContent.replace(/[\u201c\u201d]/g, "").replace(/\s+/g, " ").trim());
    });
  }

  // Settings as sentences
  for (const button of all("[role=switch]")) {
    button.addEventListener("click", () => {
      button.setAttribute("aria-checked", String(button.getAttribute("aria-checked") !== "true"));
    });
  }

  // The panel is open on the first screen and out of the way after it, unless it has a question.
  let high = scrollY < innerHeight * 0.5;
  addEventListener("scroll", () => {
    const now = scrollY < innerHeight * 0.5;
    if (now === high) return;
    high = now;
    if (orb.state === "idle") rest(0);
  }, { passive: true });
  document.addEventListener("visibilitychange", () => { if (!document.hidden) wake(); });

  show("idle", "Jarvis", HELLO);
  if (!high) notch.classList.add("shut");

  // Parts rise as they come into view.
  if ("IntersectionObserver" in window && !calm.matches) {
    root.classList.add("moves");
    const watcher = new IntersectionObserver((seen) => {
      let order = 0;
      for (const one of seen) {
        if (!one.isIntersecting) continue;
        one.target.style.setProperty("--late", `${order++ * 0.08}s`);
        one.target.classList.add("in");
        watcher.unobserve(one.target);
      }
    }, { rootMargin: "0px 0px -8% 0px" });
    for (const one of all(".rise")) watcher.observe(one);
  }
})();
