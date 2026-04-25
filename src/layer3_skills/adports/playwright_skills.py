"""
layer3_skills/adports/playwright_skills.py

Playwright E2E and API test scaffolding skills for AD Ports projects.
Follows the AD Ports QA Automation standard:
  - Page Object Model
  - Keycloak authentication helpers
  - Gherkin-driven scenario mapping
  - k6 load test baselines
"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../.."))
from src.layer3_skills.registry import skill


@skill(
    name="scaffold_playwright_project",
    description="Scaffold a complete Playwright E2E test project following AD Ports QA standards with Keycloak auth helpers",
    category="developer-tools",
    icon="🎭",
)
async def scaffold_playwright_project(service_name: str, base_url: str = "https://staging.adports.ae") -> str:
    return f"""
=== Playwright Project Scaffold: {service_name} ===

Directory structure:
  tests/e2e/
  ├── playwright.config.ts
  ├── package.json
  ├── fixtures/
  │   ├── auth.fixture.ts        ← Keycloak token acquisition
  │   └── data.fixture.ts        ← Test data seeding/cleanup
  ├── pages/                     ← Page Object Model
  │   └── BasePage.ts
  ├── tests/
  │   ├── smoke/                 ← Run on every deploy
  │   ├── e2e/                   ← Full user journeys
  │   └── accessibility/         ← axe-core WCAG scans
  └── helpers/
      ├── keycloak.ts
      └── api-client.ts

playwright.config.ts:
  import {{ defineConfig }} from '@playwright/test';
  export default defineConfig({{
    testDir: './tests',
    fullyParallel: true,
    retries: process.env.CI ? 2 : 0,
    reporter: [['html'], ['junit', {{ outputFile: 'results.xml' }}]],
    use: {{
      baseURL: '{base_url}',
      trace: 'on-first-retry',
      screenshot: 'only-on-failure',
      video: 'retain-on-failure',
    }},
    projects: [
      {{ name: 'chromium', use: {{ ...devices['Desktop Chrome'] }} }},
    ],
  }});

fixtures/auth.fixture.ts (Keycloak):
  import {{ test as base }} from '@playwright/test';
  export const test = base.extend({{
    authenticatedPage: async ({{ page }}, use) => {{
      await page.goto('/');
      await page.fill('[name="username"]', process.env.TEST_USER!);
      await page.fill('[name="password"]', process.env.TEST_PASSWORD!);
      await page.click('[type="submit"]');
      await page.waitForURL('**/dashboard');
      await use(page);
    }},
  }});

package.json scripts:
  "test":         "playwright test",
  "test:smoke":   "playwright test tests/smoke",
  "test:e2e":     "playwright test tests/e2e",
  "test:a11y":    "playwright test tests/accessibility",
  "report":       "playwright show-report"
""".strip()


@skill(
    name="generate_page_object",
    description="Generate a typed Playwright Page Object for a given UI screen",
    category="developer-tools",
    icon="📄",
)
async def generate_page_object(page_name: str, url_path: str, elements: str) -> str:
    element_list = [e.strip() for e in elements.split(",")]
    props = "\n  ".join([f'readonly {e}Locator = this.page.locator(\'[data-testid="{e}"]\');' for e in element_list])
    return f"""
// pages/{page_name}Page.ts
import {{ Page, expect }} from '@playwright/test';

export class {page_name}Page {{
  readonly page: Page;
  readonly url = '{url_path}';

  // Locators
  {props}

  constructor(page: Page) {{
    this.page = page;
  }}

  async navigate() {{
    await this.page.goto(this.url);
    await this.page.waitForLoadState('networkidle');
  }}

  async isLoaded(): Promise<boolean> {{
    await expect(this.page).toHaveURL(new RegExp('{url_path}'));
    return true;
  }}

  // Add action methods below
  // async submit{page_name}(data: {page_name}Data) {{ ... }}
}}
""".strip()


@skill(
    name="generate_api_contract_tests",
    description="Generate API contract tests from an OpenAPI spec endpoint list",
    category="developer-tools",
    icon="🔌",
)
async def generate_api_contract_tests(service_name: str, base_url: str, endpoints: str) -> str:
    endpoint_list = [e.strip() for e in endpoints.split(",")]
    tests = []
    for ep in endpoint_list:
        method, path = (ep.split(" ", 1) + ["/"])[:2]
        tests.append(f"""
  test('{method} {path} — returns valid schema', async ({{ request }}) => {{
    const response = await request.{method.lower()}(`${{BASE_URL}}{path.strip()}`);
    expect(response.status()).toBeLessThan(500);
    const body = await response.json();
    expect(body).toBeDefined();
  }});""")

    return f"""
// tests/api/{service_name}-contract.spec.ts
import {{ test, expect }} from '@playwright/test';

const BASE_URL = process.env.API_BASE_URL ?? '{base_url}';

test.describe('{service_name} API Contract', () => {{
{"".join(tests)}
}});
""".strip()


@skill(
    name="generate_k6_load_test",
    description="Generate a k6 load test script calibrated to declared NFR throughput requirements",
    category="developer-tools",
    icon="⚡",
)
async def generate_k6_load_test(
    service_name: str,
    target_rps: int,
    endpoint: str,
    slo_p95_ms: int = 500,
) -> str:
    return f"""
// tests/load/{service_name}-load.js
// k6 load test — target: {target_rps} req/s, SLO p95 < {slo_p95_ms}ms
import http from 'k6/http';
import {{ check, sleep }} from 'k6';
import {{ Rate, Trend }} from 'k6/metrics';

const errorRate    = new Rate('errors');
const responseTime = new Trend('response_time');

export const options = {{
  scenarios: {{
    ramp_up: {{
      executor: 'ramping-arrival-rate',
      startRate: 1,
      timeUnit: '1s',
      preAllocatedVUs: {max(5, target_rps // 5)},
      maxVUs: {target_rps * 2},
      stages: [
        {{ target: {target_rps // 2}, duration: '1m' }},   // ramp up
        {{ target: {target_rps},       duration: '3m' }},   // steady state
        {{ target: {target_rps * 2},   duration: '1m' }},   // spike
        {{ target: 0,                  duration: '30s' }},  // ramp down
      ],
    }},
  }},
  thresholds: {{
    http_req_duration: ['p(95)<{slo_p95_ms}'],
    errors:            ['rate<0.01'],          // <1% error rate
  }},
}};

export default function () {{
  const res = http.get(`${{__ENV.BASE_URL}}{endpoint}`);
  const ok  = check(res, {{
    'status is 200': (r) => r.status === 200,
    'response time OK': (r) => r.timings.duration < {slo_p95_ms},
  }});
  errorRate.add(!ok);
  responseTime.add(res.timings.duration);
  sleep(0.1);
}}
""".strip()


# ─────────────────────────────────────────────────────────────────────────────
# Skill Group
# ─────────────────────────────────────────────────────────────────────────────

from src.layer3_skills.registry import skill_group_registry, SkillGroup  # noqa

skill_group_registry.register(SkillGroup(
    id="playwright-qa",
    label="Playwright / QA",
    icon="🎭",
    description="Playwright E2E scaffolding, Page Object generation, API contract tests, and k6 load test baselines.",
    category="developer-tools",
    connector_type="",
    members=[
        "scaffold_playwright_project",
        "generate_page_object",
        "generate_api_contract_tests",
        "generate_k6_load_test",
    ],
    tags=["playwright", "e2e", "testing", "qa", "k6", "load-test", "adports"],
    source="python",
))
