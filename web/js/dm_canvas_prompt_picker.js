import { app } from "../../../scripts/app.js";

const NODE_NAME = "DMCanvasPromptPicker";
const NODE_WIDTH = 560;

const COLORS = {
  bg: "#08090a",
  panel: "#101113",
  field: "#191b1f",
  fieldHover: "#202329",
  border: "#2c3036",
  softBorder: "#22262b",
  text: "#f4f4f5",
  muted: "#a0a3aa",
  dim: "#696d75",
  accent: "#ff6a3d",
  accentSoft: "rgba(255, 106, 61, 0.14)",
};

function el(tag, styles = {}, props = {}) {
  const node = document.createElement(tag);
  Object.assign(node.style, styles);
  Object.assign(node, props);
  return node;
}

function stopGraphEvents(node) {
  for (const type of [
    "pointerdown",
    "pointerup",
    "mousedown",
    "mouseup",
    "click",
    "dblclick",
    "contextmenu",
    "touchstart",
    "touchend",
    "wheel",
    "keydown",
    "keyup",
    "input",
  ]) {
    node.addEventListener(type, (event) => event.stopPropagation());
  }
  return node;
}

function scalar(value, fallback = "") {
  if (Array.isArray(value)) return value.length ? value[0] : fallback;
  return value === undefined || value === null ? fallback : value;
}

function collection(value) {
  if (Array.isArray(value) && value.length === 1 && Array.isArray(value[0])) {
    return value[0];
  }
  return value;
}

function parseJson(value, fallback) {
  try {
    const parsed = JSON.parse(String(value || ""));
    return parsed;
  } catch (_) {
    return fallback;
  }
}

function normalizeRecommendations(value) {
  let source = value;
  if (typeof source === "string") source = parseJson(source, []);
  if (!Array.isArray(source)) return [];
  return source
    .map((item, position) => ({
      index: Number(item?.index) || position + 1,
      emoji: String(item?.emoji || ""),
      title: String(item?.title || `推荐 ${position + 1}`),
      prompt: String(item?.prompt || ""),
    }))
    .filter((item) => item.prompt.trim());
}

function normalizeMentionNames(value) {
  let source = value;
  if (typeof source === "string") {
    const parsed = parseJson(source, null);
    source = Array.isArray(parsed) ? parsed : source.split(/[\n,;，；]+/);
  }
  if (!Array.isArray(source)) return [];

  const names = [];
  const seen = new Set();
  for (const item of source) {
    const name = String(item || "").trim().replace(/^@+/, "");
    if (!name) continue;
    const key = name.toLocaleLowerCase();
    if (seen.has(key)) continue;
    seen.add(key);
    names.push(name);
  }
  return names;
}

function hideWidget(widget) {
  if (!widget) return;
  widget.type = "hidden";
  widget.hidden = true;
  widget.options = Object.assign({}, widget.options || {}, { hidden: true });
  widget.computeSize = () => [0, -4];
  widget.draw = () => {};
  widget.mouse = () => false;
  if (widget.element) widget.element.style.display = "none";
}

function markDirty(node) {
  app.graph?.setDirtyCanvas?.(true, true);
}

function cleanupDomWidget(node) {
  if (!node.widgets) return;
  for (let index = node.widgets.length - 1; index >= 0; index -= 1) {
    const widget = node.widgets[index];
    if (widget?.name !== "dm_canvas_prompt_picker") continue;
    widget.element?.remove?.();
    node.widgets.splice(index, 1);
  }
}

function button(label, title, styles = {}) {
  return stopGraphEvents(
    el(
      "button",
      Object.assign(
        {
          height: "32px",
          padding: "0 12px",
          border: `1px solid ${COLORS.border}`,
          borderRadius: "7px",
          background: COLORS.field,
          color: COLORS.text,
          cursor: "pointer",
          fontSize: "12px",
          fontWeight: "700",
          letterSpacing: "0",
        },
        styles
      ),
      { type: "button", textContent: label, title }
    )
  );
}

app.registerExtension({
  name: "dm_canvas.prompt_picker",
  async beforeRegisterNodeDef(nodeType, nodeData) {
    if (nodeData.name !== NODE_NAME) return;

    const originalCreated = nodeType.prototype.onNodeCreated;
    const originalConfigured = nodeType.prototype.onConfigure;
    const originalExecuted = nodeType.prototype.onExecuted;

    nodeType.prototype.onConfigure = function () {
      const result = originalConfigured
        ? originalConfigured.apply(this, arguments)
        : undefined;
      setTimeout(() => this._dmPromptPickerRestore?.(), 0);
      return result;
    };

    nodeType.prototype.onExecuted = function (message) {
      const result = originalExecuted
        ? originalExecuted.apply(this, arguments)
        : undefined;
      this._dmPromptPickerApplyExecution?.(message || {});
      return result;
    };

    nodeType.prototype.onNodeCreated = function () {
      const result = originalCreated
        ? originalCreated.apply(this, arguments)
        : undefined;
      const node = this;
      cleanupDomWidget(node);

      const widgets = node.widgets || [];
      const selectedWidget = widgets.find((item) => item.name === "selected_index");
      const editedWidget = widgets.find((item) => item.name === "edited_prompt");
      const cacheWidget = widgets.find((item) => item.name === "recommendation_cache");
      const mentionWidget = widgets.find((item) => item.name === "mention_cache");
      const hiddenWidgets = [selectedWidget, editedWidget, cacheWidget, mentionWidget];
      hiddenWidgets.forEach(hideWidget);

      if (!selectedWidget || !editedWidget || !cacheWidget || !mentionWidget) {
        console.error("[DMCanvas] Prompt Picker hidden widgets are missing.");
        return result;
      }

      let recommendations = normalizeRecommendations(cacheWidget.value);
      let mentionNames = normalizeMentionNames(mentionWidget.value);
      let activeIndex = Number(selectedWidget.value) || recommendations[0]?.index || 1;
      let confirmed = false;
      let suggestionItems = [];

      const root = stopGraphEvents(
        el("div", {
          width: "100%",
          boxSizing: "border-box",
          display: "flex",
          flexDirection: "column",
          gap: "9px",
          padding: "10px",
          background: COLORS.bg,
          border: `1px solid ${COLORS.border}`,
          borderRadius: "8px",
          color: COLORS.text,
          fontFamily: "Inter, system-ui, -apple-system, BlinkMacSystemFont, sans-serif",
          overflow: "visible",
        })
      );

      const header = el("div", {
        display: "flex",
        alignItems: "center",
        justifyContent: "space-between",
        gap: "12px",
      });
      header.appendChild(
        el(
          "div",
          { fontSize: "12px", fontWeight: "750", color: COLORS.text },
          { textContent: "选择一个方向" }
        )
      );
      const countLabel = el("div", { fontSize: "10px", color: COLORS.dim });
      header.appendChild(countLabel);
      root.appendChild(header);

      const recommendationList = el("div", {
        display: "flex",
        flexDirection: "column",
        gap: "6px",
        maxHeight: "220px",
        overflowY: "auto",
      });
      root.appendChild(recommendationList);

      const editorHeader = el("div", {
        display: "flex",
        alignItems: "center",
        justifyContent: "space-between",
        gap: "8px",
        marginTop: "2px",
      });
      editorHeader.appendChild(
        el(
          "div",
          { fontSize: "11px", fontWeight: "700", color: COLORS.muted },
          { textContent: "编辑确认" }
        )
      );
      const statusLabel = el("div", { fontSize: "10px", color: COLORS.dim });
      editorHeader.appendChild(statusLabel);
      root.appendChild(editorHeader);

      const editorWrap = el("div", { position: "relative" });
      const editor = stopGraphEvents(
        el(
          "textarea",
          {
            display: "block",
            width: "100%",
            height: "112px",
            resize: "vertical",
            boxSizing: "border-box",
            padding: "10px 11px",
            border: `1px solid ${COLORS.border}`,
            borderRadius: "7px",
            outline: "none",
            background: COLORS.field,
            color: COLORS.text,
            fontSize: "12.5px",
            lineHeight: "1.55",
            letterSpacing: "0",
            fontFamily: "inherit",
          },
          { placeholder: "选择一条推荐后，可在这里继续编辑，也可以输入 @好友" }
        )
      );
      editorWrap.appendChild(editor);

      const suggestions = el("div", {
        position: "absolute",
        zIndex: "20",
        left: "8px",
        right: "8px",
        bottom: "8px",
        display: "none",
        maxHeight: "126px",
        overflowY: "auto",
        padding: "5px",
        background: "#111317",
        border: `1px solid ${COLORS.border}`,
        borderRadius: "7px",
        boxShadow: "0 8px 24px rgba(0, 0, 0, 0.42)",
      });
      editorWrap.appendChild(suggestions);
      root.appendChild(editorWrap);

      const mentionSection = el("div", {
        display: "flex",
        alignItems: "center",
        gap: "7px",
        minHeight: "28px",
      });
      mentionSection.appendChild(
        el(
          "span",
          { flexShrink: "0", color: COLORS.dim, fontSize: "10px", fontWeight: "700" },
          { textContent: "@好友" }
        )
      );
      const mentionChips = el("div", {
        display: "flex",
        alignItems: "center",
        gap: "5px",
        overflowX: "auto",
        minWidth: "0",
        paddingBottom: "2px",
      });
      mentionSection.appendChild(mentionChips);
      root.appendChild(mentionSection);

      const footer = el("div", {
        display: "flex",
        justifyContent: "flex-end",
        gap: "7px",
      });
      const resetButton = button("恢复默认", "恢复当前推荐的原始内容", {
        color: COLORS.muted,
        background: "transparent",
      });
      const confirmButton = button("确认输出", "保存编辑内容，运行工作流后从 final_prompt 输出", {
        borderColor: COLORS.accent,
        background: COLORS.accent,
        color: "#101010",
      });
      footer.appendChild(resetButton);
      footer.appendChild(confirmButton);
      root.appendChild(footer);

      function currentRecommendation() {
        return (
          recommendations.find((item) => item.index === activeIndex) ||
          recommendations[0] ||
          null
        );
      }

      function setStatus(label, color = COLORS.dim) {
        statusLabel.textContent = label;
        statusLabel.style.color = color;
      }

      function persistEditor(value) {
        selectedWidget.value = activeIndex;
        confirmed = false;
        setStatus("已修改，等待确认", COLORS.accent);
        markDirty(node);
      }

      function insertMention(name) {
        const clean = String(name || "").replace(/^@+/, "");
        if (!clean) return;
        const start = editor.selectionStart ?? editor.value.length;
        const end = editor.selectionEnd ?? start;
        const before = editor.value.slice(0, start);
        const after = editor.value.slice(end);
        const tokenMatch = before.match(/@[^\s@]*$/u);
        const replaceStart = tokenMatch ? start - tokenMatch[0].length : start;
        const prefix = editor.value.slice(0, replaceStart);
        const needsSpace = prefix && !/\s$/u.test(prefix);
        const inserted = `${needsSpace ? " " : ""}@${clean} `;
        editor.value = `${prefix}${inserted}${after}`;
        const cursor = prefix.length + inserted.length;
        editor.focus();
        editor.setSelectionRange(cursor, cursor);
        persistEditor(editor.value);
        hideSuggestions();
      }

      function hideSuggestions() {
        suggestions.style.display = "none";
        suggestions.innerHTML = "";
        suggestionItems = [];
      }

      function renderSuggestions() {
        const cursor = editor.selectionStart ?? editor.value.length;
        const before = editor.value.slice(0, cursor);
        const token = before.match(/@([^\s@]*)$/u);
        if (!token || !mentionNames.length) {
          hideSuggestions();
          return;
        }
        const query = token[1].toLocaleLowerCase();
        suggestionItems = mentionNames
          .filter((name) => name.toLocaleLowerCase().includes(query))
          .slice(0, 6);
        if (!suggestionItems.length) {
          hideSuggestions();
          return;
        }
        suggestions.innerHTML = "";
        for (const name of suggestionItems) {
          const item = button(`@${name}`, `插入 @${name}`, {
            width: "100%",
            height: "28px",
            display: "block",
            textAlign: "left",
            border: "none",
            background: "transparent",
            color: COLORS.text,
          });
          item.addEventListener("mouseenter", () => {
            item.style.background = COLORS.fieldHover;
          });
          item.addEventListener("mouseleave", () => {
            item.style.background = "transparent";
          });
          item.addEventListener("mousedown", (event) => event.preventDefault());
          item.addEventListener("click", () => insertMention(name));
          suggestions.appendChild(item);
        }
        suggestions.style.display = "block";
      }

      function renderMentions() {
        mentionChips.innerHTML = "";
        if (!mentionNames.length) {
          mentionChips.appendChild(
            el(
              "span",
              { color: COLORS.dim, fontSize: "10px", whiteSpace: "nowrap" },
              { textContent: "连接头像索引节点的 avatar_names" }
            )
          );
          return;
        }
        for (const name of mentionNames) {
          const chip = button(`@${name}`, `插入 @${name}`, {
            height: "26px",
            padding: "0 9px",
            borderColor: COLORS.softBorder,
            background: COLORS.panel,
            color: COLORS.muted,
            whiteSpace: "nowrap",
          });
          chip.addEventListener("click", () => insertMention(name));
          mentionChips.appendChild(chip);
        }
      }

      function selectRecommendation(item) {
        activeIndex = item.index;
        selectedWidget.value = item.index;
        editor.value = item.prompt;
        editedWidget.value = item.prompt;
        confirmed = false;
        setStatus("使用默认内容");
        renderRecommendations();
        markDirty(node);
      }

      function renderRecommendations() {
        recommendationList.innerHTML = "";
        countLabel.textContent = recommendations.length
          ? `${recommendations.length} 条推荐`
          : "等待输入";

        if (!recommendations.length) {
          recommendationList.appendChild(
            el(
              "div",
              {
                padding: "20px 12px",
                border: `1px dashed ${COLORS.border}`,
                borderRadius: "7px",
                color: COLORS.dim,
                fontSize: "11px",
                textAlign: "center",
              },
              { textContent: "连接推荐内容后运行一次，即可自动生成可选列表" }
            )
          );
          return;
        }

        for (const item of recommendations) {
          const active = item.index === activeIndex;
          const card = stopGraphEvents(
            el("button", {
              width: "100%",
              minHeight: "58px",
              display: "grid",
              gridTemplateColumns: "34px 1fr 22px",
              gap: "9px",
              alignItems: "center",
              padding: "8px 9px",
              boxSizing: "border-box",
              border: `1px solid ${active ? COLORS.accent : COLORS.softBorder}`,
              borderRadius: "7px",
              background: active ? COLORS.accentSoft : COLORS.panel,
              color: COLORS.text,
              cursor: "pointer",
              textAlign: "left",
              fontFamily: "inherit",
            })
          );
          card.type = "button";
          card.title = item.prompt;
          card.appendChild(
            el(
              "div",
              {
                width: "34px",
                height: "34px",
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                borderRadius: "7px",
                background: active ? COLORS.accent : COLORS.field,
                color: active ? "#111" : COLORS.text,
                fontSize: "18px",
              },
              { textContent: item.emoji || "·" }
            )
          );
          const copy = el("div", { minWidth: "0" });
          copy.appendChild(
            el(
              "div",
              {
                marginBottom: "3px",
                color: COLORS.text,
                fontSize: "12px",
                fontWeight: "750",
                overflow: "hidden",
                textOverflow: "ellipsis",
                whiteSpace: "nowrap",
              },
              { textContent: item.title }
            )
          );
          copy.appendChild(
            el(
              "div",
              {
                display: "-webkit-box",
                overflow: "hidden",
                WebkitBoxOrient: "vertical",
                WebkitLineClamp: "2",
                color: COLORS.muted,
                fontSize: "10.5px",
                lineHeight: "1.35",
              },
              { textContent: item.prompt }
            )
          );
          card.appendChild(copy);
          card.appendChild(
            el(
              "div",
              {
                width: "18px",
                height: "18px",
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                borderRadius: "50%",
                border: `1px solid ${active ? COLORS.accent : COLORS.border}`,
                background: active ? COLORS.accent : "transparent",
                color: active ? "#111" : "transparent",
                fontSize: "11px",
                fontWeight: "900",
              },
              { textContent: "✓" }
            )
          );
          card.addEventListener("mouseenter", () => {
            if (!active) card.style.background = COLORS.fieldHover;
          });
          card.addEventListener("mouseleave", () => {
            if (!active) card.style.background = COLORS.panel;
          });
          card.addEventListener("click", () => selectRecommendation(item));
          recommendationList.appendChild(card);
        }
      }

      function restoreFromWidgets() {
        recommendations = normalizeRecommendations(cacheWidget.value);
        mentionNames = normalizeMentionNames(mentionWidget.value);
        const available = new Set(recommendations.map((item) => item.index));
        activeIndex = Number(selectedWidget.value) || recommendations[0]?.index || 1;
        if (recommendations.length && !available.has(activeIndex)) {
          activeIndex = recommendations[0].index;
          selectedWidget.value = activeIndex;
        }
        const selected = currentRecommendation();
        editor.value = String(editedWidget.value || selected?.prompt || "");
        setStatus(
          selected && editor.value !== selected.prompt ? "已确认编辑" : "使用默认内容",
          selected && editor.value !== selected.prompt ? COLORS.accent : COLORS.dim
        );
        renderRecommendations();
        renderMentions();
        resizeNode();
      }

      function applyExecution(message) {
        const rawRecommendations = collection(message.recommendations || []);
        const nextRecommendations = normalizeRecommendations(rawRecommendations);
        const rawMentions = collection(message.mention_names || []);
        const nextMentions = normalizeMentionNames(rawMentions);
        const nextCache = String(
          scalar(message.recommendation_cache, JSON.stringify(nextRecommendations))
        );
        const sourceChanged = String(cacheWidget.value || "") !== nextCache;

        recommendations = nextRecommendations;
        mentionNames = nextMentions;
        cacheWidget.value = nextCache;
        mentionWidget.value = JSON.stringify(mentionNames);
        activeIndex = Number(scalar(message.selected_index, 0)) || recommendations[0]?.index || 1;
        selectedWidget.value = activeIndex;

        const finalPrompt = String(scalar(message.final_prompt, ""));
        editedWidget.value = finalPrompt;
        editor.value = finalPrompt;
        confirmed = true;
        setStatus("已同步输出", COLORS.muted);
        renderRecommendations();
        renderMentions();
        resizeNode();
        markDirty(node);
      }

      editor.addEventListener("focus", () => {
        editor.style.borderColor = COLORS.accent;
        editor.style.boxShadow = `0 0 0 2px ${COLORS.accentSoft}`;
      });
      editor.addEventListener("blur", () => {
        editor.style.borderColor = COLORS.border;
        editor.style.boxShadow = "none";
        setTimeout(hideSuggestions, 120);
      });
      editor.addEventListener("input", () => {
        persistEditor(editor.value);
        renderSuggestions();
      });
      editor.addEventListener("click", renderSuggestions);
      editor.addEventListener("keyup", (event) => {
        if (event.key === "Escape") hideSuggestions();
        else renderSuggestions();
      });

      resetButton.addEventListener("click", () => {
        const selected = currentRecommendation();
        if (!selected) return;
        editor.value = selected.prompt;
        editedWidget.value = selected.prompt;
        confirmed = false;
        setStatus("已恢复默认");
        hideSuggestions();
        markDirty(node);
      });

      confirmButton.addEventListener("click", () => {
        editedWidget.value = editor.value;
        selectedWidget.value = activeIndex;
        confirmed = true;
        setStatus("已确认，运行后输出", COLORS.accent);
        hideSuggestions();
        markDirty(node);
      });

      function resizeNode() {
        const widgetHeight = Math.max(430, root.scrollHeight || 0);
        if (domWidget) domWidget.computeSize = () => [NODE_WIDTH - 20, widgetHeight];
        const inputRows = Math.max(2, node.inputs?.length || 0);
        const desiredHeight = Math.max(560, 92 + inputRows * 22 + widgetHeight);
        node.setSize?.([NODE_WIDTH, desiredHeight]);
        if (node.size) node.size[1] = desiredHeight;
        markDirty(node);
      }

      let domWidget = node.addDOMWidget("dm_canvas_prompt_picker", "div", root, {
        serialize: false,
        hideOnZoom: false,
      });

      node._dmPromptPickerRestore = restoreFromWidgets;
      node._dmPromptPickerApplyExecution = applyExecution;
      restoreFromWidgets();
      requestAnimationFrame(resizeNode);
      setTimeout(resizeNode, 100);

      return result;
    };
  },
});
