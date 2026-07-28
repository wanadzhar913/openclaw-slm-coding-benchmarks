# Resources

Some helpful resources I found along the way.

## Configuring OpenClaw
- [OpenClaw 🦞 Docker 🐳 install](https://docs.openclaw.ai/install/docker#manual-flow)
- [OpenClaw 🦞 Hosting configurations with local models](https://docs.openclaw.ai/install/docker#host-local-providers)
- [OpenClaw 🦞 Tool plugins](https://docs.openclaw.ai/plugins/tool-plugins)
- [Bug: Infinite Tool Call Loops @ GitHub Issue](https://github.com/openclaw/openclaw/issues/9912)
- [Configuration — agents](https://docs.openclaw.ai/gateway/config-agents/)
- [Installing extra python packages](hhttps://docs.openclaw.ai/install/docker/#environment-variables)
- [Debugging OpenClaw in Practice: When ClawHub Skills Don’t Load and QQ Bot Can Receive Messages but Can’t Reply](https://medium.com/@gymayong/debugging-openclaw-in-practice-when-clawhub-skills-dont-load-and-qq-bot-can-receive-messages-but-8f8fba0da250?sharedUserId=adzhar.faiq)

## Serving Engines
- [vLLM [CPU]](https://docs.vllm.ai/en/stable/getting_started/installation/cpu/#pre-built-images)
- [How to Run vLLM on CPU - Full Setup Guide](https://youtu.be/szB1efupeFQ?si=vKwDwf2VBS7WkAbF)
- [`dtype` selection on vLLm [CPU]](https://docs.vllm.ai/en/stable/getting_started/installation/cpu/#which-dtype-should-be-used)
- [llama.cpp Docker setup guide](https://github.com/ggml-org/llama.cpp/blob/master/docs/docker.md)
- [llama.cpp on OpenVino](https://github.com/ggml-org/llama.cpp/blob/master/docs/backend/OPENVINO.md)
- [llama.cpp server arguments](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md)
- [Why we chose `K_M` over `K_S` quantization models](https://www.reddit.com/r/LocalLLaMA/comments/159nrh5/comment/jtguzmx/?utm_source=share&utm_medium=web3x&utm_name=web3xcss&utm_term=1&utm_content=share_button) - in `_S` (which stands for small), the models have **all their tensors quantized**, while that's not the case in `_M` (medium).
- [VRAM formula: `VRAM-required​≈(8Parameter Count×Bits per Weight​)×1.25`*](https://medium.com/@ekansh.jain2011/squeezing-every-drop-of-performance-out-of-llama-cpp-the-practitioners-guide-to-local-ai-2bcc3663f06f)

**Necessary buffer for your K/V cache and runtime overhead.*

## Datasets
- [openai/openai_humaneval](https://huggingface.co/datasets/openai/openai_humaneval) - This handwritten dataset includes 164 Python programming problems with a function sig- nature, docstring, body, and several unit tests.
- [MultiFileTest paper](https://arxiv.org/html/2502.06556v5) - For multi-file, unit test generation coding tasks, we took a sample question from this paper based on Scenario 1: Vanilla Unit Test Generation (Section 3: Unit Test Generation). We chose the Python [stock](https://github.com/YiboWANG214/ProjectTest/tree/main/dataset/Python/stock) problem due to it being relatively short. We also use adapt their [prompt](https://github.com/YiboWANG214/ProjectTest/blob/main/ProjectTest/Python/original_prompt.json#L115). Much like the paper, we benchmarked on Execution Rate (the percentage of projects in which the generated test suites compile/execute successfully) and Coverage Rate (`pytest ... --cov=my_package`). However, we leave out Correctness Rate due to complexity.
- **Special mention:** [SWE-bench Datasets](https://www.swebench.com/SWE-bench/guides/datasets/) - SWE-bench offers multiple datasets for evaluating language models on software engineering tasks. We initially wanted to use a sample task from [SWE-bench/SWE-bench](https://huggingface.co/datasets/SWE-bench/SWE-bench) on 🤗 (which is their full benchamrk from diverse repositories) but decided that it would be too complex as we'd have to download the specific repository (at a specific commit hash) to our machine. Also, it's worth noting that SWE-bench uses a [Docker-based evaluation harness](https://www.swebench.com/SWE-bench/guides/docker_setup/) to ensure consistent, reproducible results across different platforms. This containerized approach would've eliminated environment discrepancies and provides isolated environments for each evaluation task. Hindsight is 20/20, after all!

## Prompt Engineering
- [Prompting 101 | Code w/ Claude](https://youtu.be/ysPbXH0LpIE?si=ZQPzL66alI0m09Um)

## Miscellaneous
- [KV Cache Refresher](https://medium.com/@saad.ahmed1926q/kv-cache-explained-intuitively-2b425a36dfc7)
- [Production-grade engineering skills for AI coding agents @ addyosmani](https://github.com/addyosmani/agent-skills/tree/main)
- [PyTest skill from Microsoft's debugpy](https://github.com/microsoft/debugpy/blob/main/.claude/skills/pytest/SKILL.md)
- [A curated list of awesome MDC files for Cursor projects.](https://github.com/benallfree/awesome-mdc/tree/main/rules)
