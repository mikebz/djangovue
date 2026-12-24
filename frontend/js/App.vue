<template>
  <!-- Main application component representing the entry point for the Vue app -->
  <main class="app-shell">
    <section class="hero">
      <p class="eyebrow">Starter template</p>
      <h1>Django + Vue</h1>
      <p class="lede">
        Django 6 serves this page and Vue 3 renders it, with Vite building the
        assets. One repository, one backend service, one frontend build.
      </p>
      <div class="actions">
        <a
          href="https://github.com/mikebz/djangovue"
          target="_blank"
          rel="noopener noreferrer"
          class="primary-action"
          >GitHub</a
        >
        <a
          href="https://docs.djangoproject.com/"
          target="_blank"
          rel="noopener noreferrer"
          >Django docs</a
        >
        <a href="https://vuejs.org/" target="_blank" rel="noopener noreferrer"
          >Vue docs</a
        >
        <a href="https://vite.dev/" target="_blank" rel="noopener noreferrer"
          >Vite docs</a
        >
      </div>
    </section>
  </main>
</template>

<style scoped>
.app-shell {
  min-height: 100vh;
  display: grid;
  place-items: center;
  padding: clamp(1rem, 4vw, 2rem);
}

.hero {
  width: min(100%, 44rem);
  padding: clamp(2rem, 4vw, 4rem);
  border: 1px solid var(--color-border);
  border-radius: 1.5rem;
  background: var(--color-surface);
  box-shadow: var(--shadow-card);
}

.eyebrow {
  margin: 0 0 0.75rem;
  font-size: 0.85rem;
  font-weight: 700;
  letter-spacing: 0.16em;
  text-transform: uppercase;
  color: var(--color-eyebrow);
}

h1 {
  margin: 0;
  font-size: clamp(2.25rem, 7vw, 4.5rem);
  line-height: 1.05;
  letter-spacing: -0.04em;
}

.lede {
  margin: 1.25rem 0 0;
  font-size: 1.05rem;
  line-height: 1.65;
  color: var(--color-ink-soft);
}

/*
 * Explicit column counts rather than wrapping: four links divide evenly into
 * one, two, or four columns, so no row is left with an orphan or a gap.
 */
.actions {
  display: grid;
  gap: 0.75rem;
  margin-top: 2rem;
}

@media (min-width: 24rem) {
  .actions {
    grid-template-columns: repeat(2, 1fr);
  }
}

@media (min-width: 44rem) {
  .actions {
    grid-template-columns: repeat(4, 1fr);
  }
}

.actions a {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 0.85rem 0.5rem;
  border-radius: 999px;
  text-decoration: none;
  font-weight: 700;
  color: var(--color-ink);
  background: var(--color-button);
  transition: transform 0.18s ease, box-shadow 0.18s ease, background-color 0.18s ease;
}

.actions a.primary-action {
  background: var(--color-ink);
  color: var(--color-on-ink);
}

.actions a.primary-action:hover {
  background: var(--color-accent);
}

.actions a:hover {
  transform: translateY(-1px);
  box-shadow: var(--shadow-raised);
}

.actions a:focus-visible {
  outline: 3px solid var(--color-accent);
  outline-offset: 2px;
  transform: translateY(-1px);
  box-shadow: var(--shadow-raised);
}

@media (prefers-reduced-motion: reduce) {
  .actions a {
    transition: none;
  }

  .actions a:hover,
  .actions a:focus-visible {
    transform: none;
  }
}
</style>
