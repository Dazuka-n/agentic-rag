// k6 load test: 30 VUs for 2 min against POST /query.
//   k6 run scripts/load_test.js                         # localhost:8000
//   k6 run -e BASE_URL=http://<alb-dns> scripts/load_test.js
import http from "k6/http";
import { check, sleep } from "k6";

const BASE_URL = __ENV.BASE_URL || "http://localhost:8000";

export const options = {
  vus: 30,
  duration: "2m",
  thresholds: {
    http_req_duration: ["p(95)<3000"],
    http_req_failed: ["rate<0.01"],
  },
};

const QUESTIONS = [
  "What are the customer due diligence requirements for opening a savings account?",
  "When is a periodic KYC update required for high-risk customers?",
  "Can a lending service provider hold borrower funds under the digital lending guidelines?",
  "What must the Key Fact Statement disclose to a borrower?",
  "What is the priority sector lending target for domestic scheduled commercial banks?",
  "How are loans to small and marginal farmers classified under PSL?",
  "What are the four layers in the scale based regulation framework for NBFCs?",
  "When does an account become a non-performing asset?",
  "What provisioning applies to a doubtful asset outstanding for more than three years?",
  "What is the minimum Common Equity Tier 1 ratio under Basel III in India?",
  "How is the capital conservation buffer calculated?",
  "What is the minimum Liquidity Coverage Ratio banks must maintain?",
  "Which assets qualify as Level 1 high quality liquid assets?",
  "What net worth must a payment aggregator maintain?",
  "What is the escrow account requirement for payment aggregators?",
  "Who is allowed to store card-on-file data after tokenisation?",
  "What does the Fair Practices Code say about loan recovery practices?",
  "What must an NBFC disclose in its loan sanction letter?",
  "What are the exit strategy requirements in IT outsourcing agreements?",
  "Within how many hours must a bank report a cyber incident to RBI?",
];

export default function () {
  const q = QUESTIONS[Math.floor(Math.random() * QUESTIONS.length)];
  const res = http.post(`${BASE_URL}/query`, JSON.stringify({ query: q }), {
    headers: { "Content-Type": "application/json" },
    tags: { name: "POST /query" },
  });
  check(res, {
    "status 200": (r) => r.status === 200,
    "has answer": (r) => {
      try {
        const b = r.json();
        return typeof (b.answer ?? b.text) === "string";
      } catch (_) {
        return false;
      }
    },
  });
  sleep(1);
}
