// A small DOM for the tests of the page's DOM modules under node: only what those modules use (elements with
// children, text, attributes, listeners, focus). Not a browser: layout, events' default actions and CSS are absent.

class FakeNode {
  constructor(tag) {
    Object.assign(this, { tagName: tag.toUpperCase(), children: [], parentElement: null, attrs: {}, dataset: {}, listeners: {},
      hidden: false, disabled: false, className: "", value: "", scrollTop: 0, scrollHeight: 0, clientHeight: 0, own: "" });
    const node = this;
    this.classList = {
      list: () => node.className.split(/\s+/).filter(Boolean),
      contains(c) { return this.list().includes(c); },
      add(c) { if (!this.contains(c)) node.className = [...this.list(), c].join(" "); },
      remove(c) { node.className = this.list().filter((x) => x !== c).join(" "); },
      toggle(c, on) { if (on === undefined ? !this.contains(c) : on) this.add(c); else this.remove(c); },
    };
  }
  setAttribute(k, v) {
    this.attrs[k] = String(v);
    if (k.startsWith("data-")) this.dataset[k.slice(5).replace(/-(.)/g, (_, c) => c.toUpperCase())] = String(v);
    if (k === "value") this.value = String(v);
    if (k === "hidden") this.hidden = true;
  }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  append(...kids) {
    for (const k of kids) {
      const n = k instanceof FakeNode ? k : Object.assign(new FakeNode("#text"), { own: String(k) });
      n.parentElement = this;
      this.children.push(n);
    }
  }
  get textContent() { return this.own + this.children.map((c) => c.textContent).join(""); }
  set textContent(v) {
    if (this.contains(globalThis.document.activeElement)) globalThis.document.activeElement = globalThis.document.body;
    this.children = [];
    this.own = String(v);
  }
  contains(n) { for (let x = n; x; x = x.parentElement) if (x === this) return true; return false; }
  all() { return this.children.flatMap((c) => [c, ...c.all()]); }
  querySelectorAll(sel) {
    const m = /^(?:\.([\w-]+)|\[data-([\w-]+)\]|([\w-]+))$/.exec(sel);
    if (!m) throw new Error("fakedom: selector " + sel);
    return this.all().filter((n) => (m[1] ? n.classList.contains(m[1]) : m[2] ? m[2] in n.dataset : n.tagName === m[3].toUpperCase()));
  }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); }
  removeEventListener(t, f) { this.listeners[t] = (this.listeners[t] || []).filter((x) => x !== f); }
  fire(t, ev) { for (const f of this.listeners[t] || []) f({ type: t, target: this, preventDefault() {}, stopPropagation() {}, ...ev }); }
  click() { this.fire("click"); }
  focus() { globalThis.document.activeElement = this; }
  getBoundingClientRect() { return { left: 0, top: 0, width: 100, height: 100 }; }
  setPointerCapture() {}
}

export function installDom() {
  const body = new FakeNode("body");
  globalThis.document = { body, activeElement: body, documentElement: new FakeNode("html"),
    createElement: (t) => new FakeNode(t), createElementNS: (_, t) => new FakeNode(t) };
  globalThis.Element = FakeNode;
  return { body, node: (t) => new FakeNode(t || "div") };
}
