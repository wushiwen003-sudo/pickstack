import { bindings, defineConfig } from "cf/config"

export default defineConfig({
	worker: {
		name: "pickstack",
		compatibilityDate: "2026-12-15",
		compatibilityFlags: ["python_workers"],
		entrypoint: "cloudflare/entry.py",
		env: {
			DB: bindings.d1({ id: "ca0a06e5-7d1b-4c1a-8cf0-f9ce4db7882e" }),
		},
	},
})
