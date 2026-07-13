import { app } from "../../../scripts/app.js";
import { api } from "../../../scripts/api.js";

const NODE_NAME = "DMCanvasChatInput";
const MIN_ROWS = 1;
const MAX_ROWS = 10;
const BASE_USER_ID = 10000000000;

const COLORS = {
  bg: "#070707",
  panel: "#101112",
  field: "#242424",
  fieldHover: "#2d2d2d",
  border: "#303236",
  softBorder: "#24262a",
  text: "#f4f4f5",
  muted: "#9b9ba1",
  dim: "#66676d",
  accent: "#ff6a3d",
  accentSoft: "rgba(255, 106, 61, 0.14)",
  image: "#79b7ff",
  imageSoft: "rgba(121, 183, 255, 0.14)",
  danger: "#6b2b2d",
};

const OUTPUTS = [
  ["trigger_text", "STRING"],
  ["context_text", "STRING"],
  ["images", "IMAGE"],
  ["image_count", "INT"],
  ["image_map", "STRING"],
  ["vlm_images", "IMAGE"],
  ["user_names", "STRING"],
];

const NODE_WIDTH = 640;
const DOM_WIDGET_Y = 150;

const TRIGGER_MODES = [
  ["typing", "▰", "输入框文字"],
  ["long_press_text", "☝", "长按文字"],
  ["none", "–", "无 trigger"],
];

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
  ]) {
    node.addEventListener(type, (event) => event.stopPropagation());
  }
  return node;
}

function emptyRow(user = "") {
  return { user, type: "text", text: "", image: "" };
}

function normalizeRow(row) {
  return {
    user:
      typeof row?.user === "string"
        ? row.user
        : typeof row?.speaker === "string"
          ? row.speaker
          : "",
    type: row?.type === "image" || row?.content_type === "image" ? "image" : "text",
    text: typeof row?.text === "string" ? row.text : "",
    image: typeof row?.image === "string" ? row.image : "",
  };
}

function parseRows(value) {
  try {
    const parsed = JSON.parse(value || "[]");
    return Array.isArray(parsed) ? parsed.map(normalizeRow) : [];
  } catch (_) {
    return [];
  }
}

function ensureRows(rows) {
  const next = rows.length
    ? rows.map(normalizeRow).slice(0, MAX_ROWS)
    : [emptyRow("zhangyu")];
  while (next.length < MIN_ROWS) {
    next.push(emptyRow(next[next.length - 1]?.user || ""));
  }
  return next;
}

function quoteText(value) {
  return JSON.stringify(String(value || "").trim());
}

function hideWidget(widget) {
  widget.type = "hidden";
  widget.hidden = true;
  widget.options = Object.assign({}, widget.options || {}, { hidden: true });
  widget.computeSize = () => [0, -4];
  widget.draw = () => {};
  widget.mouse = () => false;
  if (widget.element) widget.element.style.display = "none";
}

function cleanupNativeInputs(node) {
  if (!node.inputs) return;
  for (let index = node.inputs.length - 1; index >= 0; index -= 1) {
    const input = node.inputs[index];
    if (input && /^row_\d+_image$/.test(input.name || "")) {
      node.removeInput(index);
    }
  }
}

function cleanupNativeOutputs(node) {
  const current = (node.outputs || []).map((output) => output?.name || "");
  const desired = OUTPUTS.map(([name]) => name);
  if (
    current.length === desired.length &&
    current.every((name, index) => name === desired[index])
  ) {
    return;
  }

  const currentIsDesiredPrefix = current.every(
    (name, index) => name === desired[index]
  );
  if (currentIsDesiredPrefix && current.length < desired.length) {
    for (let index = current.length; index < OUTPUTS.length; index += 1) {
      const [name, type] = OUTPUTS[index];
      node.addOutput(name, type);
    }
    return;
  }

  while (node.outputs && node.outputs.length) {
    node.removeOutput(node.outputs.length - 1);
  }
  for (const [name, type] of OUTPUTS) {
    node.addOutput(name, type);
  }
}

function cleanupDomWidgets(node) {
  if (!node.widgets) return;
  for (let index = node.widgets.length - 1; index >= 0; index -= 1) {
    const widget = node.widgets[index];
    if (widget?.name !== "dm_canvas_rows") continue;
    if (widget.element?.remove) widget.element.remove();
    node.widgets.splice(index, 1);
  }
}

function pinWidgetStart(node) {
  node.widgets_start_y = DOM_WIDGET_Y;
}

function cleanupNativeWidgets(node) {
  if (!node.widgets) return;
  const hiddenNames = new Set([
    "rows_json",
    "trigger_type",
    "trigger_operator",
    "trigger_target",
    "trigger_image",
  ]);
  for (const widget of node.widgets) {
    if (hiddenNames.has(widget.name)) hideWidget(widget);
  }
}

function ensureHiddenTextWidget(node, name, defaultValue = "") {
  let widget = node.widgets?.find((item) => item.name === name);
  if (!widget && typeof node.addWidget === "function") {
    widget = node.addWidget("text", name, defaultValue, () => {});
  }
  if (widget && (widget.value === undefined || widget.value === null)) {
    widget.value = defaultValue;
  }
  if (widget) hideWidget(widget);
  return widget;
}

function markDirty(node) {
  if (app.graph?.setDirtyCanvas) app.graph.setDirtyCanvas(true, true);
}

function userTokenFactory(rows, triggerOperator) {
  const ids = new Map();
  const nextToken = (username) => {
    const cleanName = String(username || "").trim() || "unknown";
    if (!ids.has(cleanName)) {
      ids.set(cleanName, BASE_USER_ID + ids.size + 1);
    }
    return `[${ids.get(cleanName)}]${cleanName}`;
  };

  for (const row of rows) {
    if (String(row.user || "").trim()) nextToken(row.user);
  }
  if (String(triggerOperator || "").trim()) nextToken(triggerOperator);
  return nextToken;
}

function buildPreview(rows, triggerType, triggerOperator, triggerTarget) {
  const normalizedRows = ensureRows(rows);
  const tokenFor = userTokenFactory(normalizedRows, triggerOperator);
  const imageMap = [];
  const lines = [];

  for (let index = 0; index < normalizedRows.length; index += 1) {
    const row = normalizedRows[index];
    if (row.type === "image") {
      const imageRef = `image${imageMap.length + 1}`;
      imageMap.push({
        row: index + 1,
        ref: imageRef,
        user: String(row.user || "").trim() || "unknown",
        image_name: row.image || "",
      });
      lines.push(`${tokenFor(row.user)} (user): [${imageRef}]`);
      continue;
    }
    if (String(row.text || "").trim()) {
      lines.push(`${tokenFor(row.user)} (user): ${quoteText(row.text)}`);
    }
  }

  let trigger = "";
  if (triggerType === "typing") {
    trigger = `trigger: typing | operator=${tokenFor(triggerOperator)} | target=${quoteText(triggerTarget)}`;
  } else if (triggerType === "long_press_text") {
    trigger = `trigger: long_press_text | target=${quoteText(triggerTarget)}`;
  }

  const context = [
    "--------------------------------------------------------",
    ...lines,
    "--------------------------------------------------------",
  ].join("\n");

  return {
    trigger,
    context,
    imageCount: imageMap.length,
    imageMap,
  };
}

function pillInput(props = {}) {
  const input = stopGraphEvents(
    el(
      "input",
      {
        width: "100%",
        height: "34px",
        padding: "0 12px",
        boxSizing: "border-box",
        background: COLORS.field,
        color: COLORS.text,
        border: `1px solid ${COLORS.field}`,
        borderRadius: "7px",
        outline: "none",
        fontSize: "13px",
        fontWeight: "650",
        letterSpacing: "0",
      },
      Object.assign({ type: "text" }, props)
    )
  );
  input.addEventListener("focus", () => {
    input.style.borderColor = COLORS.accent;
    input.style.boxShadow = `0 0 0 2px ${COLORS.accentSoft}`;
  });
  input.addEventListener("blur", () => {
    input.style.borderColor = COLORS.field;
    input.style.boxShadow = "none";
  });
  return input;
}

function iconButton(label, title, styles = {}) {
  return stopGraphEvents(
    el(
      "button",
      Object.assign(
        {
          width: "28px",
          height: "28px",
          flexShrink: "0",
          border: "none",
          borderRadius: "7px",
          background: COLORS.field,
          color: COLORS.text,
          cursor: "pointer",
          fontSize: "14px",
          fontWeight: "800",
          lineHeight: "1",
        },
        styles
      ),
      { type: "button", textContent: label, title }
    )
  );
}

function modeButton(label, active, title, onClick, color = COLORS.accent, soft = COLORS.accentSoft) {
  const btn = iconButton(label, title, {
    height: "30px",
    minWidth: "34px",
    width: "auto",
    padding: "0 9px",
    background: active ? color : "transparent",
    color: active ? "#111" : COLORS.muted,
    fontSize: label.length > 1 ? "11px" : "13px",
    boxShadow: active ? `0 0 0 2px ${soft}` : "none",
  });
  btn.addEventListener("click", onClick);
  return btn;
}

function segmentedButtonGroup() {
  return el("div", {
    height: "34px",
    display: "flex",
    alignItems: "center",
    gap: "3px",
    padding: "2px",
    background: "#18191b",
    border: `1px solid ${COLORS.softBorder}`,
    borderRadius: "8px",
    boxSizing: "border-box",
  });
}

async function uploadImage(file) {
  const form = new FormData();
  form.append("image", file, file.name);
  form.append("overwrite", "false");
  const response = await api.fetchApi("/upload/image", {
    method: "POST",
    body: form,
  });
  if (!response.ok) throw new Error(`Upload failed: ${response.status}`);
  const data = await response.json();
  return `${data.subfolder ? `${data.subfolder}/` : ""}${data.name}`;
}

function thumbnailUrl(filename) {
  if (!filename) return "";
  const parts = filename.split("/");
  let subfolder = "";
  let name = filename;
  if (parts.length > 1) {
    name = parts.pop();
    subfolder = parts.join("/");
  }
  const qs = new URLSearchParams({
    filename: name,
    type: "input",
    subfolder,
    rand: String(Math.random()),
  });
  return `/view?${qs.toString()}`;
}

app.registerExtension({
  name: "dm_canvas.chat_input.simple",
  async beforeRegisterNodeDef(nodeType, nodeData) {
    if (nodeData.name !== NODE_NAME) return;

    const onNodeCreated = nodeType.prototype.onNodeCreated;
    const onConfigure = nodeType.prototype.onConfigure;

    nodeType.prototype.onConfigure = function () {
      const result = onConfigure ? onConfigure.apply(this, arguments) : undefined;
      pinWidgetStart(this);
      cleanupNativeInputs(this);
      cleanupNativeOutputs(this);
      cleanupNativeWidgets(this);
      setTimeout(() => {
        pinWidgetStart(this);
        cleanupNativeInputs(this);
        cleanupNativeOutputs(this);
        cleanupNativeWidgets(this);
        markDirty(this);
      }, 0);
      return result;
    };

    nodeType.prototype.onNodeCreated = function () {
      const result = onNodeCreated ? onNodeCreated.apply(this, arguments) : undefined;
      const node = this;
      cleanupNativeInputs(node);
      cleanupNativeOutputs(node);
      cleanupDomWidgets(node);
      pinWidgetStart(node);

      const widgets = node.widgets || [];
      const rowsWidget = widgets.find((widget) => widget.name === "rows_json");
      const triggerTypeWidget = widgets.find((widget) => widget.name === "trigger_type");
      const triggerOperatorWidget = widgets.find((widget) => widget.name === "trigger_operator");
      const triggerTargetWidget = widgets.find((widget) => widget.name === "trigger_target");
      const triggerImageWidget = ensureHiddenTextWidget(node, "trigger_image", "");
      if (!rowsWidget || !triggerTypeWidget || !triggerOperatorWidget || !triggerTargetWidget) {
        console.error("[DMCanvas] required hidden widgets missing");
        return result;
      }

      cleanupNativeWidgets(node);
      setTimeout(() => {
        cleanupNativeInputs(node);
        cleanupNativeOutputs(node);
        cleanupNativeWidgets(node);
      }, 0);

      let rows = ensureRows(parseRows(rowsWidget.value));
      if (!TRIGGER_MODES.some(([value]) => value === triggerTypeWidget.value)) {
        triggerTypeWidget.value = "typing";
      }
      if (triggerImageWidget) triggerImageWidget.value = "";

      let previewTrigger;
      let previewContext;
      let previewMeta;
      let triggerModeGroup;

      const sync = () => {
        rowsWidget.value = JSON.stringify(rows);
        updatePreview();
        markDirty(node);
      };

      const root = stopGraphEvents(el("div", {
        display: "flex",
        flexDirection: "column",
        gap: "7px",
        padding: "9px",
        marginTop: "-4px",
        background: `linear-gradient(180deg, ${COLORS.panel}, ${COLORS.bg})`,
        color: COLORS.text,
        border: `1px solid ${COLORS.border}`,
        borderRadius: "9px",
        boxSizing: "border-box",
        width: "100%",
        height: "auto",
        minHeight: "0",
        overflow: "visible",
        fontFamily: "Inter, system-ui, -apple-system, BlinkMacSystemFont, sans-serif",
      }));

      const triggerCard = el("div", {
        display: "grid",
        gridTemplateColumns: "154px 118px 1fr",
        gap: "6px",
        alignItems: "center",
        padding: "7px",
        background: "#0b0b0c",
        border: `1px solid ${COLORS.softBorder}`,
        borderRadius: "9px",
      });

      const triggerOperator = pillInput({
        placeholder: "keyimin",
        value: triggerOperatorWidget.value || "",
      });
      triggerOperator.addEventListener("input", (event) => {
        triggerOperatorWidget.value = event.target.value;
        sync();
        renderTriggerMode();
      });

      triggerModeGroup = segmentedButtonGroup();
      const renderTriggerMode = () => {
        triggerModeGroup.innerHTML = "";
        for (const [value, icon, title] of TRIGGER_MODES) {
          triggerModeGroup.appendChild(
            modeButton(icon, triggerTypeWidget.value === value, title, () => {
              triggerTypeWidget.value = value;
              renderTriggerMode();
              sync();
            })
          );
        }
      };

      const triggerTarget = pillInput({
        placeholder: "正在输入的内容",
        value: triggerTargetWidget.value || "",
      });
      triggerTarget.addEventListener("input", (event) => {
        triggerTargetWidget.value = event.target.value;
        sync();
      });
      triggerCard.appendChild(triggerOperator);
      triggerCard.appendChild(triggerModeGroup);
      triggerCard.appendChild(triggerTarget);
      root.appendChild(triggerCard);

      const list = el("div", {
        display: "flex",
        flexDirection: "column",
        gap: "6px",
        padding: "7px",
        background: "#050505",
        border: `1px solid ${COLORS.softBorder}`,
        borderRadius: "9px",
        maxHeight: "390px",
        overflowY: "auto",
      });
      root.appendChild(list);

      const add = iconButton("+", "添加一条", {
        width: "34px",
        height: "30px",
        background: COLORS.accentSoft,
        color: COLORS.accent,
        fontSize: "22px",
        alignSelf: "flex-start",
        marginLeft: "3px",
      });
      add.addEventListener("click", () => {
        if (rows.length >= MAX_ROWS) return;
        rows.push(emptyRow(rows[rows.length - 1]?.user || ""));
        render();
      });
      root.appendChild(add);

      const preview = el("div", {
        display: "flex",
        flexDirection: "column",
        gap: "6px",
        padding: "8px",
        background: "#0b0c0e",
        border: `1px solid ${COLORS.softBorder}`,
        borderRadius: "9px",
      });
      const previewHeader = el("div", {
        display: "flex",
        alignItems: "center",
        justifyContent: "space-between",
        gap: "8px",
      });
      previewHeader.appendChild(
        el(
          "div",
          { color: COLORS.muted, fontSize: "11px", fontWeight: "750" },
          { textContent: "Live Preview" }
        )
      );
      previewMeta = el("div", { color: COLORS.dim, fontSize: "10px" });
      previewHeader.appendChild(previewMeta);
      preview.appendChild(previewHeader);
      previewTrigger = el("pre", {
        margin: "0",
        padding: "7px 8px",
        maxHeight: "56px",
        overflow: "auto",
        background: "#15171a",
        borderRadius: "7px",
        color: "#f1f1f1",
        fontSize: "10.5px",
        lineHeight: "1.35",
        whiteSpace: "pre-wrap",
        wordBreak: "break-word",
        fontFamily: "Menlo, Monaco, Consolas, monospace",
      });
      previewContext = el("pre", {
        margin: "0",
        padding: "7px 8px",
        maxHeight: "142px",
        overflow: "auto",
        background: "#15171a",
        borderRadius: "7px",
        color: "#e8e8e8",
        fontSize: "10.5px",
        lineHeight: "1.35",
        whiteSpace: "pre-wrap",
        wordBreak: "break-word",
        fontFamily: "Menlo, Monaco, Consolas, monospace",
      });
      preview.appendChild(previewTrigger);
      preview.appendChild(previewContext);
      root.appendChild(preview);

      function renderTypeSwitch(row) {
        const group = segmentedButtonGroup();
        group.style.justifyContent = "center";
        group.appendChild(
          modeButton("Aa", row.type === "text", "文字", () => {
            row.type = "text";
            sync();
            render();
          })
        );
        group.appendChild(
          modeButton("▧", row.type === "image", "图片", () => {
            row.type = "image";
            sync();
            render();
          })
        );
        return group;
      }

      function renderContent(row) {
        if (row.type === "image") {
          const upload = stopGraphEvents(
            el("label", {
              height: "34px",
              minWidth: "0",
              padding: "0 10px",
              background: COLORS.field,
              color: row.image ? COLORS.text : COLORS.muted,
              borderRadius: "7px",
              border: `1px solid ${row.image ? COLORS.imageSoft : COLORS.field}`,
              display: "flex",
              alignItems: "center",
              gap: "7px",
              boxSizing: "border-box",
              cursor: "pointer",
              overflow: "hidden",
              fontSize: "13px",
              fontWeight: "650",
            })
          );
          const fileInput = el("input", { display: "none" }, {
            type: "file",
            accept: "image/png,image/jpeg,image/webp,image/gif",
          });
          upload.appendChild(fileInput);
          if (row.image) {
            const img = el("img", {
              width: "24px",
              height: "24px",
              objectFit: "cover",
              borderRadius: "5px",
              flexShrink: "0",
            });
            img.src = thumbnailUrl(row.image);
            upload.appendChild(img);
          }
          upload.appendChild(
            el(
              "span",
              {
                overflow: "hidden",
                textOverflow: "ellipsis",
                whiteSpace: "nowrap",
              },
              { textContent: row.image || "选择图片" }
            )
          );
          fileInput.addEventListener("change", async (event) => {
            const file = event.target.files && event.target.files[0];
            if (!file) return;
            upload.style.opacity = "0.55";
            try {
              row.image = await uploadImage(file);
              row.type = "image";
              sync();
              render();
            } catch (err) {
              console.error("[DMCanvas] image upload failed", err);
              alert(`图片上传失败：${err.message}`);
              upload.style.opacity = "1";
            }
          });
          return upload;
        }

        const text = pillInput({
          placeholder: "输入消息",
          value: row.text || "",
        });
        text.addEventListener("input", (event) => {
          row.text = event.target.value;
          sync();
        });
        return text;
      }

      function renderRow(row, index) {
        const line = el("div", {
          display: "grid",
          gridTemplateColumns: "154px 82px 1fr 28px",
          gap: "6px",
          alignItems: "center",
        });

        const user = pillInput({
          placeholder: "zhangyu",
          value: row.user || "",
        });
        user.addEventListener("input", (event) => {
          row.user = event.target.value;
          sync();
        });
        line.appendChild(user);
        line.appendChild(renderTypeSwitch(row));
        line.appendChild(renderContent(row));

        const remove = iconButton("×", "删除", {
          background: rows.length <= MIN_ROWS ? "#1b1b1b" : COLORS.danger,
          color: rows.length <= MIN_ROWS ? COLORS.muted : COLORS.text,
        });
        remove.disabled = rows.length <= MIN_ROWS;
        remove.addEventListener("click", () => {
          if (rows.length <= MIN_ROWS) return;
          rows.splice(index, 1);
          render();
        });
        line.appendChild(remove);

        line.addEventListener("mouseenter", () => {
          line.querySelectorAll("input, label").forEach((item) => {
            if (item.style.background === COLORS.field) item.style.background = COLORS.fieldHover;
          });
        });
        line.addEventListener("mouseleave", () => {
          line.querySelectorAll("input, label").forEach((item) => {
            if (item.style.background === COLORS.fieldHover) item.style.background = COLORS.field;
          });
        });
        return line;
      }

      function updatePreview() {
        if (!previewTrigger || !previewContext) return;
        const built = buildPreview(
          rows,
          triggerTypeWidget.value || "typing",
          triggerOperatorWidget.value || "",
          triggerTargetWidget.value || ""
        );
        previewTrigger.textContent = built.trigger || "(no trigger)";
        previewContext.textContent = built.context;
        previewMeta.textContent = `${rows.length} rows / ${built.imageCount} images`;
      }

      function estimateWidgetHeight() {
        const rowCount = Math.max(MIN_ROWS, Math.min(rows.length, MAX_ROWS));
        const rowHeight = 34;
        const listHeight = Math.min(
          390,
          14 + rowCount * rowHeight + Math.max(0, rowCount - 1) * 6
        );
        const triggerHeight = 50;
        const addHeight = 30;
        const previewHeight = 232;
        const rootPadding = 18;
        const gaps = 7 * 3;
        return rootPadding + triggerHeight + listHeight + addHeight + previewHeight + gaps;
      }

      function resizeNodeToContent() {
        const widgetHeight = Math.max(root.scrollHeight || 0, estimateWidgetHeight());
        pinWidgetStart(node);
        if (domWidget) {
          domWidget.computeSize = () => [NODE_WIDTH - 20, widgetHeight];
          domWidget.y = DOM_WIDGET_Y;
          domWidget.last_y = DOM_WIDGET_Y;
        }
        const desiredHeight = Math.max(620, Math.min(1040, DOM_WIDGET_Y + widgetHeight + 54));
        if (typeof node.setSize === "function") {
          node.setSize([NODE_WIDTH, desiredHeight]);
        } else {
          node.size = [NODE_WIDTH, desiredHeight];
        }
        if (node.size) node.size[1] = desiredHeight;
        if (node.graph?.setDirtyCanvas) node.graph.setDirtyCanvas(true, true);
      }

      function scheduleResizeToContent() {
        resizeNodeToContent();
        if (typeof requestAnimationFrame === "function") {
          requestAnimationFrame(() => resizeNodeToContent());
        }
        setTimeout(() => resizeNodeToContent(), 80);
        setTimeout(() => resizeNodeToContent(), 240);
      }

      function render() {
        rows = ensureRows(rows);
        renderTriggerMode();
        list.innerHTML = "";
        rows.forEach((row, index) => list.appendChild(renderRow(row, index)));
        add.style.opacity = rows.length >= MAX_ROWS ? "0.35" : "1";
        scheduleResizeToContent();
        sync();
      }

      let domWidget = node.addDOMWidget("dm_canvas_rows", "div", root, {
        serialize: false,
        hideOnZoom: false,
      });
      pinWidgetStart(node);
      domWidget.y = DOM_WIDGET_Y;
      domWidget.last_y = DOM_WIDGET_Y;
      render();
      scheduleResizeToContent();

      return result;
    };
  },
});
