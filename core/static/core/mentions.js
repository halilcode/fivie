// Yanıt kutusunda @ ile kişi etiketleme. Kutuyu saran öğeye:
//   x-data="fivieMentions('/kisi-oner/', 42)"   (öneri adresi, inceleme no)
// "@de" yazınca öneriler açılır; ok tuşları + Enter/Tab ya da tıklama ile seçilir, yerine "@kullanici_adi " yazılır.
window.fivieMentions = function (url, reviewPk) {
  return {
    open: false,
    items: [],
    active: 0,
    start: -1, // "@" işaretinin metindeki yeri
    timer: null,
    seq: 0,
    box: null,
    init() {
      this.box = this.$el.querySelector("textarea");
      if (!this.box) return;
      this.box.setAttribute("autocomplete", "off");
      this.box.addEventListener("input", () => this.check());
      this.box.addEventListener("click", () => this.check());
      this.box.addEventListener("keydown", (e) => this.key(e));
      this.box.addEventListener("blur", () => setTimeout(() => (this.open = false), 150));
    },
    check() {
      const caret = this.box.selectionStart;
      const before = this.box.value.slice(0, caret);
      const m = before.match(/(^|\s)@([A-Za-z0-9_.+-]{0,30})$/);
      if (!m) { this.open = false; return; }
      this.start = caret - m[2].length - 1;
      clearTimeout(this.timer);
      this.timer = setTimeout(() => this.fetch(m[2]), 120);
    },
    async fetch(q) {
      const my = ++this.seq;
      try {
        const r = await fetch(`${url}?q=${encodeURIComponent(q)}&inceleme=${reviewPk || ""}`, { headers: { Accept: "application/json" } });
        if (!r.ok || my !== this.seq) return;
        const data = await r.json();
        this.items = data.results || [];
        this.active = 0;
        this.open = this.items.length > 0;
      } catch (e) { this.open = false; }
    },
    key(e) {
      if (!this.open) return;
      if (e.key === "ArrowDown") { e.preventDefault(); this.active = (this.active + 1) % this.items.length; }
      else if (e.key === "ArrowUp") { e.preventDefault(); this.active = (this.active - 1 + this.items.length) % this.items.length; }
      else if (e.key === "Enter" || e.key === "Tab") { e.preventDefault(); this.pick(this.items[this.active]); }
      else if (e.key === "Escape") { e.preventDefault(); this.open = false; }
    },
    pick(item) {
      if (!item) return;
      const caret = this.box.selectionStart;
      const v = this.box.value;
      const insert = `@${item.username} `;
      this.box.value = v.slice(0, this.start) + insert + v.slice(caret);
      const pos = this.start + insert.length;
      this.box.focus();
      this.box.setSelectionRange(pos, pos);
      this.open = false;
      this.box.dispatchEvent(new Event("input", { bubbles: true }));
      this.open = false;
    },
  };
};
