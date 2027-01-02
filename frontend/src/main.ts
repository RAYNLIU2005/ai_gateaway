import { createApp } from 'vue'

async function mount() {
  if (/^\/(enterprise|me)(?:\/|$)/.test(location.pathname)) {
    const { default: Workspace } = await import('./workspaces/enterprise/App')
    createApp(Workspace).mount('#app')
    return
  }
  const [{ default: App }, { router }] = await Promise.all([
    import('./App.vue'),
    import('./router'),
    import('./style.css'),
  ])
  createApp(App).use(router).mount('#app')
}

void mount()
