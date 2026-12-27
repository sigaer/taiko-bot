(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const scenes = JSON.parse($("data").textContent);
  const address = (scene, key) => "#" + scene.id + "/" + key;
  const two = number => String(number).padStart(2, "0");
  const selected = (url, text, active) => {
    const item = document.createElement(active ? "span" : "a");
    item.textContent = text;
    if (active) item.setAttribute("aria-current", "page");
    else item.href = url;
    return item;
  };
  const actors = $("mobile-actors");
  scenes.forEach(scene => actors.add(new Option(scene.name, scene.id)));
  actors.addEventListener("change", () => { location.hash = "#" + actors.value + "/1"; });

  let scene, key, page, preferText = false;
  function message(node, text) {
    // Keep a short command together when the phone wraps the line. Copying still gives the exact reply.
    const parts = (text || "").split(/(「(?:makina(?: [^」\n]+)?|推荐歌曲(?: 换一批)?|taikoupdate|更新hiroba)」)/gi);
    node.replaceChildren(...parts.map((part, i) => {
      if (i % 2 === 0) return part;
      const command = document.createElement("span");
      command.textContent = part;
      return command;
    }));
  }

  function renderReply() {
    const asText = preferText || !page.image;
    $("switcher").hidden = !page.image;
    $("text").textContent = asText ? "看图片" : "看文字";
    $("expand").hidden = asText;
    $("transcript").hidden = !asText;
    $("caption").hidden = asText || !page.caption;
    message($("transcript"), page.text);
    message($("caption"), page.caption);
    const image = $("image");
    if (page.image) {
      image.width = page.width;
      image.height = page.height;
      image.src = page.image;
      image.alt = page.text;
    } else {
      image.removeAttribute("src");
    }
  }
  $("text").onclick = () => { preferText = !preferText; renderReply(); };
  $("image").onerror = event => {
    // An incomplete copy of the full folder is still usable. Ignore errors from a previous route.
    const image = event.currentTarget;
    if (!page.image || !image.complete || image.naturalWidth) return;
    if (viewer.open) viewer.close();
    $("switcher").hidden = $("expand").hidden = true;
    $("transcript").hidden = $("caption").hidden = false;
    $("caption").textContent = "图片未能打开，下面是这条回复的文字版。";
  };

  function route(step) {
    $("actors").replaceChildren(...scenes.map(item =>
      selected(address(item, 1), item.name, item.id === scene.id && key === "1")));
    for (const [i, item] of Array.from($("actors").children).entries()) {
      item.classList.toggle("here", scenes[i] === scene);
      if (scenes[i] === scene && key !== "1") item.title = "从第一步重看";
    }
    actors.value = scene.id;
    $("role").textContent = scene.name + (page.parent ? " · 分支" : "");
    $("date").textContent = page.stamp;
    $("headline").textContent = page.title;
    $("note").textContent = page.parent ? "从「" + scene.pages[page.parent].title + "」点开的独立分支。这里的操作只影响这条分支。" : scene.note;
    $("step").textContent = two(step) + " / " + scene.steps;
    $("choose-step").setAttribute("aria-label", "第 " + step + " 步，共 " + scene.steps + " 步。查看目录");
    $("beats").replaceChildren();
    $("steps").replaceChildren();
    $("dir-title").textContent = scene.name + " · 全部步骤";
    for (let i = 1; i <= scene.steps; i++) {
      const dot = document.createElement("i");
      dot.className = i === step ? "now" : i < step ? "played" : "";
      $("beats").append(dot);
      const entry = selected(address(scene, i), scene.pages[i].title, String(i) === key);
      const number = document.createElement("b");
      number.textContent = two(i);
      entry.prepend(number);
      $("steps").append(entry);
    }
    $("simulation").hidden = !page.change;
    $("simulation").textContent = page.change;
    const prev = $("previous"), next = $("next");
    prev.hidden = page.parent ? page.parent === String(step) : step === 1;
    if (prev.hidden) prev.removeAttribute("href");
    else prev.href = address(scene, page.parent || step - 1);
    const label = page.parent ? "返回" : "上一步";
    prev.querySelector("span").textContent = label;
    prev.setAttribute("aria-label", label);
    const destination = next.querySelector("span");
    if (page.parent) {
      destination.textContent = "回到第 " + step + " 步";
      next.href = address(scene, step);
    } else if (step === scene.steps) {
      destination.textContent = "从头回放";
      next.href = address(scene, 1);
    } else {
      const prefix = document.createElement("b");
      prefix.textContent = "下一步 · ";
      destination.replaceChildren(prefix, scene.pages[step + 1].title);
      next.href = address(scene, step + 1);
    }
    next.setAttribute("aria-label", destination.textContent);
  }

  function actions() {
    const totals = page.totals;
    $("totals").replaceChildren();
    for (const [title, value] of [
      ["经验", totals.exp], ["星砂", totals.sand], ["羁绊", totals.bond], ["本周名额", totals.slots + "/12"],
      ["回忆", totals.memories], ["收藏", totals.favorites], ["清单", totals.checklist], ["本周成长", totals.growth]
    ]) {
      const group = document.createElement("span"), result = document.createElement("strong");
      result.textContent = String(value);
      group.append(title, result);
      $("totals").append(group);
    }
    $("wire").replaceChildren(...page.keyboard.map(([label, command]) => {
      const row = document.createElement("p");
      row.textContent = label + "　" + command;
      return row;
    }));
    $("buttons").replaceChildren();
    $("commands-title").hidden = !page.buttons.length;
    for (const button of page.buttons) {
      const link = selected(address(scene, button.to), button.shown || button.label, false);
      link.title = [...(button.via || []), button.wire || button.command].join(" → ");
      if (button.manual) link.classList.add("manual");
      $("buttons").append(link);
    }
    $("edge").textContent = page.parent && !page.buttons.length
      ? "这条分支已看完。返回原来的步骤，或沿路线继续。"
      : "";
    $("external").replaceChildren();
    for (const [label, command, note] of page.external) {
      const item = document.createElement("li"), name = document.createElement("span");
      name.textContent = label + "「" + command + "」";
      item.append(name, note);
      $("external").append(item);
    }
  }

  const viewer = $("viewer"), directory = $("directory");
  function draw() {
    if (viewer.open) viewer.close();
    if (directory.open) directory.close();
    const [id, target] = location.hash.slice(1).split("/");
    scene = scenes.find(item => item.id === id) || scenes[0];
    key = Object.prototype.hasOwnProperty.call(scene.pages, target) ? target : "1";
    page = scene.pages[key];
    document.title = page.title + " · " + scene.name + " · MY MAKINA";
    const pressed = page.pressed || page.command;
    const group = pressed.match(/\S+ \d+$/);
    if (group) {
      const number = document.createElement("span");
      number.textContent = group[0];
      $("command").replaceChildren(pressed.slice(0, group.index), number);
    } else $("command").textContent = pressed;
    route(Number(key.split("-")[0]));
    actions();
    renderReply();
    document.body.dataset.page = scene.id + "/" + key;
    window.scrollTo(0, 0);
  }
  function size(original) {
    $("full").classList.toggle("original", original);
    $("native-size").textContent = original ? "适应窗口" : "按原尺寸查看";
    $("scroll").scrollTo(0, 0);
  }
  $("expand").onclick = () => {
    $("full").src = page.image;
    $("full").alt = page.text;
    size(false);
    viewer.showModal();
    $("native-size").hidden = $("scroll").clientWidth >= page.width;
  };
  $("zoom-in").onclick = $("expand").onclick;
  $("native-size").onclick = () => size(!$("full").classList.contains("original"));
  $("choose-step").onclick = () => {
    directory.showModal();
    const active = $("steps").querySelector("[aria-current]");
    directory.scrollTop = active ? Math.max(0, active.offsetTop - directory.clientHeight / 2) : 0;
  };
  for (const dialog of [directory, viewer]) {
    dialog.querySelector("[autofocus]").onclick = () => dialog.close();
    dialog.addEventListener("click", event => {
      if (event.target === dialog) dialog.close();
    });
  }
  history.scrollRestoration = "manual";
  window.addEventListener("hashchange", draw);
  window.addEventListener("keydown", event => {
    if (event.ctrlKey || event.altKey || event.metaKey || event.shiftKey ||
        directory.open || viewer.open || event.target === actors) return;
    if (event.key === "ArrowLeft" && !$("previous").hidden) $("previous").click();
    if (event.key === "ArrowRight") $("next").click();
  });
  draw();
})();
