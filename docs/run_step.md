# Run app

```bash
# Restart detached backend (closing any existing one) and run TUI in the current terminal
npm run zenith
```

```bash
# windows 
Stop-Process -Name python -Force
.\.venv\Scripts\activate; python -m server.main serve   

npm run dev:frontend

```

llama-server \
  -m gpt-oss-20b-UD-Q6_K_XL.gguf \
  -c 32768 \
  -np 1 \
  -t 10 \
  -tb 10 \
  -b 3072 \
  -ub 768 \
  --flash-attn on \
  -ctk q4_0 \
  -ctv q4_0 \
  --cache-ram 2048 \
  --host 0.0.0.0

  

llama-server \
 -m oss-20b-Q8_0.gguf \
  -c 22000 \
  -np 1 \
  -t 10 \
  -tb 10 \
  -b 3072 \
  -ub 768 \
  --flash-attn on \
  -ctk q4_0 \
  -ctv q4_0 \
    --reasoning on \
  --reasoning-budget 1024 \
  --cache-ram 1024 \
  --host 0.0.0.0

  llama-server \
  -m oss-20b-Q8_0.gguf \
  -c 36864 \
  -np 1 \
  -t 10 \
  -tb 10 \
  -b 3072 \
  -ub 768 \
  --flash-attn on \
  -ctk q8_0 \
  -ctv q8_0 \
  --reasoning on \
  --reasoning-budget 1024 \
  --cache-ram 1024 \
  --no-warmup \
  --port 8080
---

## RECOMMENDED: 32K hard ceiling, llama-server only, oss-20b-Q8_0 only

Memory-verified at 32,768 ctx (weights 11.28 GiB + compute ~1.2 GiB + q8_0 KV 0.80 GiB ≈ 13.28 GiB of 18.0).

```bash
llama-server \
  -m oss-20b-Q8_0.gguf \
  -c 32768 \
  -np 1 \
  -t 10 \
  -tb 10 \
  -b 3072 \
  -ub 768 \
  --flash-attn on \
  -ctk q8_0 \
  -ctv q8_0 \
  --reasoning on \
  --reasoning-budget 1024 \
  --reasoning-budget-message "\n\n[Reasoning budget reached. Stop deliberating and write the final answer now.]" \
  --cache-ram 1024 \
  --no-warmup
```

### Client rules (measured, non-negotiable)

1. **`max_tokens` must be >= 2048.** At 1400/1600/1800 the model returns an EMPTY
   response (all budget consumed by reasoning). Verified. At 2048 content appears.
2. **`reasoning_effort` must be sent as `chat_template_kwargs`, never top-level.**
   Top-level is silently dropped by llama.cpp's OpenAI endpoint.
3. **Use `reasoning_effort: "low"`.** Capability eval: low 15/15 vs medium 15/15,
   but medium costs 2.25x tokens (4288 vs 1904) and 2.3x wall time. No accuracy gain.
4. **Never use `reasoning_effort: "high"`.** Starves even at max_tokens=4096.
   Verified on 3 separate budgets. It is unusable at this memory ceiling.
5. **Keep the system prefix byte-identical** across turns. Prefix cache cuts TTFT
   from 5649 ms to 29 ms (190x). One slot only - one agent tab at a time.
6. **Set temperature 0.3, top_p 0.95, seed fixed** for agent work.

### Known prompt-processing cost at depth (measured)
4k=440 t/s, 8k=480, 16k=381, 24k=315, 30k=273 t/s. Prefill cost grows
superlinearly in wall time: 16k=47s, 24k=85s, 30k=122s. Avoid re-sending
large contexts; rely on the prefix cache.
