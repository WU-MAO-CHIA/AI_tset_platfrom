<template>
  <div class="login-container">
    <aside class="login-side">
      <div class="brand">
        <img src="/favicon.svg" width="30" height="30" alt="" />
        自動化測試平台
      </div>
      <figure class="script-example" aria-label="Robot Framework 範例腳本">
        <figcaption>
          <AppIcon name="code" />
          <span>homepage.robot</span>
          <span class="example-label">範例腳本</span>
        </figcaption>
        <ol>
          <li class="section">*** Settings ***</li>
          <li><span>Library</span>{{ '    ' }}SeleniumLibrary</li>
          <li><span>Test Teardown</span>{{ '    ' }}Close All Browsers</li>
          <li></li>
          <li class="section">*** Variables ***</li>
          <li><b>${URL}</b>{{ '    ' }}<em>https://example.com</em></li>
          <li></li>
          <li class="section">*** Test Cases ***</li>
          <li class="test-name">驗證首頁標題</li>
          <li>{{ '    ' }}Open Browser{{ '    ' }}<b>${URL}</b>{{ '    ' }}chrome</li>
          <li>{{ '    ' }}Title Should Be{{ '    ' }}<em>Example Domain</em></li>
        </ol>
      </figure>
      <p class="framework">Robot Framework</p>
    </aside>

    <div class="login-main">
      <form class="login-form" @submit.prevent="handleLogin">
        <h1>登入</h1>
        <p class="subtitle">使用管理員提供的帳號</p>

        <div class="field">
          <label for="login-username">帳號</label>
          <div class="input-wrap">
            <AppIcon name="account" />
            <input id="login-username" v-model="form.username" type="text" placeholder="輸入帳號" autocomplete="username" required />
          </div>
        </div>
        <div class="field">
          <label for="login-password">密碼</label>
          <div class="input-wrap">
            <AppIcon name="lock" />
            <input id="login-password" v-model="form.password" :type="showPassword ? 'text' : 'password'"
              placeholder="輸入密碼" autocomplete="current-password" required />
            <button class="reveal" type="button" :aria-label="showPassword ? '隱藏密碼' : '顯示密碼'"
              aria-controls="login-password" @click="showPassword = !showPassword">
              <AppIcon :name="showPassword ? 'hidden' : 'eye'" :size="20" />
            </button>
          </div>
        </div>

        <p v-if="errorMsg" class="error-msg" role="alert">{{ errorMsg }}</p>

        <button type="submit" class="btn-primary login-btn" :disabled="loading">
          {{ loading ? '登入中…' : '登入' }}
          <AppIcon v-if="!loading" name="arrow" />
        </button>
      </form>
    </div>
  </div>
</template>

<script setup lang="ts">
import AppIcon from '../components/AppIcon.vue'
import { isAxiosError } from 'axios'
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { afterLoginPath } from '../services/session'
import { useAuthStore } from '../stores/authStore'

const router = useRouter()
const route = useRoute()
const authStore = useAuthStore()

const form = ref({ username: '', password: '' })
const loading = ref(false)
const errorMsg = ref('')

const showPassword = ref(false)

async function handleLogin() {
  if (loading.value) return
  errorMsg.value = ''
  loading.value = true
  try {
    await authStore.login(form.value.username, form.value.password)
    await router.replace(afterLoginPath(route.query.report))
  } catch (error) {
    const status = isAxiosError(error) ? error.response?.status : undefined
    if (status === 429) errorMsg.value = '登入次數過多，請稍後再試'
    else if (status === 401 || status === 403) errorMsg.value = '帳號或密碼錯誤，請重試'
    else errorMsg.value = '目前無法登入，請稍後再試'
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
.login-container {
  display: grid;
  grid-template-columns: 1fr 1fr;
  min-height: 100vh;
  min-height: 100svh;
  background: var(--paper);
}
.login-side {
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 40px;
  padding: 48px 10%;
  min-width: 0;
  background: var(--editor-bg);
  color: var(--editor-text);
}
.brand { display: flex; align-items: center; gap: 12px; font-size: 1.125rem; font-weight: 600; }
.brand img { filter: brightness(0) invert(1); width: 26px; height: 26px; }
.script-example { font: 1rem/2 var(--font-mono); }
figcaption {
  display: flex;
  gap: 10px;
  align-items: center;
  font-size: 0.875rem;
  padding-bottom: 14px;
  margin-bottom: 22px;
  border-bottom: 1px solid var(--editor-line);
}
.example-label { margin-left: auto; font: 0.8125rem var(--font-sans); color: var(--editor-muted); }
li { list-style: none; white-space: pre; }
ol { counter-reset: line; }
li::before {
  counter-increment: line;
  content: counter(line);
  display: inline-block;
  width: 2ch;
  margin-right: 3ch;
  text-align: right;
  font-weight: 400;
  color: #8995a9;
  user-select: none;
}
figcaption svg, .section { color: var(--editor-blue); }
li span { color: var(--editor-violet); }
li b { color: var(--editor-gold); font-weight: 400; }
li em { color: var(--editor-mint); font-style: normal; }
.test-name { font-weight: 600; }
.framework { color: var(--editor-muted); font: 0.8125rem var(--font-mono); }

.login-main { display: grid; place-items: center; padding: 48px 32px; }
.login-form { width: 100%; max-width: 360px; }
h1 { font-size: 2rem; font-weight: 700; }
.subtitle { color: var(--ink-muted); margin: 10px 0 34px; font-size: 0.9375rem; }
.field { margin-bottom: 22px; }
.field label { display: block; font-weight: 500; margin-bottom: 8px; }
.input-wrap { display: flex; position: relative; align-items: center; color: var(--ink-muted); }
.input-wrap > svg { position: absolute; left: 14px; pointer-events: none; }
.input-wrap input { width: 100%; height: 48px; padding-inline: 43px 46px; font-size: 1rem; }
.reveal {
  display: grid;
  place-items: center;
  position: absolute;
  right: 3px;
  width: 42px;
  height: 42px;
  border: none;
  padding: 0;
  color: var(--ink-muted);
  background: transparent;
}
.reveal:hover { color: var(--ink); }
.error-msg { color: var(--fail); margin-bottom: 12px; }
.login-btn { width: 100%; height: 48px; margin-top: 8px; gap: 10px; font-size: 1rem; }

@media (max-width: 1199px) {
  .script-example { font-size: 0.875rem; }
  .login-side { padding-inline: 7%; }
}
@media (min-width: 921px) and (max-width: 1000px) {
  .script-example { font-size: 0.8125rem; }
}
@media (max-width: 920px) {
  .login-container { grid-template-columns: 1fr; grid-template-rows: auto 1fr; }
  .login-side { padding: 24px; }
  .brand { font-size: 1rem; gap: 10px; }
  .brand img { width: 23px; height: 23px; }
  .script-example, .framework { display: none; }
  .login-main { place-items: start center; padding: 10svh 24px 32px; }
  h1 { font-size: 1.75rem; }
  .subtitle { margin-bottom: 26px; }
}
@media (max-height: 600px) {
  .login-side { padding-block: 20px; gap: 20px; }
  .login-main { padding-block: 24px; }
}
</style>
