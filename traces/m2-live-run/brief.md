# Brief: How reliable are LLM tool-calling agents, and what failure modes dominate?

## Overview

The fetched evidence on "How reliable are LLM tool-calling agents, and what failure modes dominate?" covers 6 source(s) and 25 finding(s). On What formal definitions and taxonomies have been proposed for measuring the reliability of LLM tool‑calling agents, and how do they distinguish between success, partial success, and failure?: Despite the advancements of open-source large language models (LLMs), e.g., LLaMA, they remain significantly limited in tool-use capabilities, i.e., using external tools (APIs) to fulfill human instructions. [paper-03:E1] (and 8 more finding(s) in this group, listed in Key findings) On How do different prompting and parsing designs (e.g., chain‑of‑thought vs. structured JSON schemas) affect the correctness and latency of tool execution in LLM agents?: It also substantially mitigates the issue of hallucination, commonly encountered when prompting LLMs directly. [paper-02:E4] (and 8 more finding(s) in this group, listed in Key findings) On Which benchmark suites and datasets (e.g., Toolformer, APIBench, MathQA‑Tool) are currently used to quantify tool‑calling success rates, and what quantitative results do they report on dominant error patterns?: We introduce Toolformer, a model trained to decide which APIs to call, when to call them, what arguments to pass, and how to incorporate the results into future token prediction, using self-supervised learning with a handful of demonstrations per API. [paper-01:E2] (and 4 more finding(s) in this group, listed in Key findings) On What are the most frequently observed failure modes of LLM tool‑calling agents—such as hallucinated arguments, incorrect API signatures, or timeout errors—and how are they statistically distributed across tasks?: Can language models teach themselves to use external tools via simple APIs? [paper-01:E1] (and 12 more finding(s) in this group, listed in Key findings) On What mitigation techniques (e.g., self‑verification, constrained decoding, external validators, reinforcement‑learning from human feedback) have been experimentally shown to reduce the incidence of the dominant failure modes?: We introduce Toolformer, a model trained to decide which APIs to call, when to call them, what arguments to pass, and how to incorporate the results into future token prediction, using self-supervised learning with a handful of demonstrations per API. [paper-01:E2] (and 3 more finding(s) in this group, listed in Key findings) On general: We release Gorilla, a finetuned LLaMA-based model that surpasses the performance of GPT-4 on writing API calls. [paper-02:E2] (and 8 more finding(s) in this group, listed in Key findings)

## Key findings

- Can language models teach themselves to use external tools via simple APIs? [paper-01:E1]
  Excerpt: In this paper, we show that LMs can teach themselves to use external tools via simple APIs and achieve the best of both worlds.
- We introduce Toolformer, a model trained to decide which APIs to call, when to call them, what arguments to pass, and how to incorporate the results into future token prediction, using self-supervised learning with a handful of demonstrations per API. [paper-01:E2]
  Excerpt: We introduce Toolformer, a model trained to decide which APIs to call, when to call them, what arguments to pass, and how to best incorporate the results into future token prediction. This is done in a self-supervised way, requiring nothing more than a handful of demonstrations for each API.
- Toolformer achieves substantially improved zero-shot performance across a variety of downstream tasks, often competitive with much larger models, without sacrificing its core language modeling abilities. [paper-01:E3]
  Excerpt: Toolformer achieves substantially improved zero-shot performance across a variety of downstream tasks, often competitive with much larger models, without sacrificing its core language modeling abilities.
- Their potential to effectively use tools via API calls remains unfulfilled. [paper-02:E1]
  Excerpt: However, their potential to effectively use tools via API calls remains unfulfilled.
- We release Gorilla, a finetuned LLaMA-based model that surpasses the performance of GPT-4 on writing API calls. [paper-02:E2]
  Excerpt: We release Gorilla, a finetuned LLaMA-based model that surpasses the performance of GPT-4 on writing API calls.
- When combined with a document retriever, Gorilla demonstrates a strong capability to adapt to test-time document changes, enabling flexible user updates or version changes. [paper-02:E3]
  Excerpt: When combined with a document retriever, Gorilla demonstrates a strong capability to adapt to test-time document changes, enabling flexible user updates or version changes.
- It also substantially mitigates the issue of hallucination, commonly encountered when prompting LLMs directly. [paper-02:E4]
  Excerpt: It also substantially mitigates the issue of hallucination, commonly encountered when prompting LLMs directly.
- Despite the advancements of open-source large language models (LLMs), e.g., LLaMA, they remain significantly limited in tool-use capabilities, i.e., using external tools (APIs) to fulfill human instructions. [paper-03:E1]
  Excerpt: Despite the advancements of open-source large language models (LLMs), e.g., LLaMA, they remain significantly limited in tool-use capabilities, i.e., using external tools (APIs) to fulfill human instructions.
- We first present ToolBench, an instruction-tuning dataset for tool use, which is constructed automatically using ChatGPT. [paper-03:E2]
  Excerpt: We first present ToolBench, an instruction-tuning dataset for tool use, which is constructed automatically using ChatGPT.
- To enhance the reasoning capabilities of LLMs, we develop a novel depth-first search-based decision tree algorithm. [paper-03:E3]
  Excerpt: To enhance the reasoning capabilities of LLMs, we develop a novel depth-first search-based decision tree algorithm.
- Experiments show that ToolLLaMA demonstrates a remarkable ability to execute complex instructions and generalize to unseen APIs, and exhibits comparable performance to ChatGPT. [paper-03:E4]
  Excerpt: Experiments show that ToolLLaMA demonstrates a remarkable ability to execute complex instructions and generalize to unseen APIs, and exhibits comparable performance to ChatGPT.
- relatively little work studies their intersection: settings where LLMs must integrate large volumes of dynamic, structured and unstructured multi tool outputs. [self-01:E1]
  Excerpt: While prior work has produced tool calling benchmarks and examined factuality in knowledge augmented systems, relatively little work studies their intersection: settings where LLMs must integrate large volumes of dynamic, structured and unstructured multi tool outputs.
- We introduce (1) CryptoAnalystBench, an analyst aligned benchmark of 198 production crypto and DeFi queries spanning 11 categories; (2) an agentic harness equipped with relevant crypto and DeFi tools to generate responses across multiple frontier LLMs; and (3) an evaluation pipeline with citation verification and an LLM as a judge rubric spanning four user defined success dimensions: relevance, temporal relevance, depth, and data consistency. [self-01:E2]
  Excerpt: We introduce (1) CryptoAnalystBench, an analyst aligned benchmark of 198 production crypto and DeFi queries spanning 11 categories; (2) an agentic harness equipped with relevant crypto and DeFi tools to generate responses across multiple frontier LLMs; and (3) an evaluation pipeline with citation verification and an LLM as a judge rubric spanning four user defined success dimensions: relevance, temporal relevance, depth, and data consistency.
- We find that these failures persist even in state of the art systems and can compromise high stakes decisions. [self-01:E3]
  Excerpt: We find that these failures persist even in state of the art systems and can compromise high stakes decisions.
- While the judge does not align with human annotators on precise scoring across rubric iterations, it reliably identifies critical failure modes. [self-01:E4]
  Excerpt: While the judge does not align with human annotators on precise scoring across rubric iterations, it reliably identifies critical failure modes, enabling scalable feedback for developers and researchers studying analyst style agents.
- The judge reliably identifies critical failure modes, enabling scalable feedback for developers and researchers studying analyst style agents. [self-01:E5]
  Excerpt: While the judge does not align with human annotators on precise scoring across rubric iterations, it reliably identifies critical failure modes, enabling scalable feedback for developers and researchers studying analyst style agents.
- how Large Language Model (LLM)-based network AI agents can be utilized to execute network procedures expressed as sequences of tool invocations [self-02:E1]
  Excerpt: This work studies how Large Language Model (LLM)-based network AI agents can be utilized to execute network procedures expressed as sequences of tool invocations.
- investigate four approaches, which differ in how the agent obtains the procedure and in how execution is distributed between the agent and the underlying tools [self-02:E2]
  Excerpt: We investigate four approaches, which differ in how the agent obtains the procedure and in how execution is distributed between the agent and the underlying tools.
- approaches relying on iterative agent-side reasoning incur higher latency and are more prone to execution errors, while encapsulating the procedure in a single tool reduces latency [self-02:E3]
  Excerpt: Our results show that approaches relying on iterative agent-side reasoning incur higher latency and are more prone to execution errors, while approaches where the procedure is encapsulated within a single tool, which internally orchestrates the required steps by invoking other tools, reduce latency by limiting repeated reasoning.
- all models exhibit reliability degradation as procedure length increases, revealing clear execution limits in multi-step tool-based workflows [self-02:E4]
  Excerpt: however, all models exhibit reliability degradation as procedure length increases, revealing clear execution limits in multi-step tool-based workflows.
- the model with advanced tool-calling capability maintains reliable execution over longer procedures than the other evaluated models [self-02:E5]
  Excerpt: The stress-test results further show that the model with advanced tool-calling capability maintains reliable execution over longer procedures than the other evaluated models;
- The study aims to address the gap in characterizing faults in agentic AI systems by presenting an empirical study. [self-03:E1]
  Excerpt: To address this gap, we present an empirical study of faults in agentic AI systems.
- The researchers collected 13,602 issues and pull requests from 40 repositories, selected 385 faults using stratified sampling, and derived taxonomies through grounded theory. [self-03:E2]
  Excerpt: We collected 13,602 issues and pull requests from 40 repositories and, using stratified sampling, selected 385 faults for analysis. Through grounded theory, we derived taxonomies of fault types, symptoms, and root causes.
- The analysis produced a taxonomy of 34 fault types organized into four architectural dimensions, with various root causes and recurring cross-component propagation. [self-03:E3]
  Excerpt: Our analysis produced a taxonomy of 34 fault types, organized into four architectural dimensions. These faults manifested as failures in structured-output interpretation, tool calls, runtime execution, and exception handling, with root causes including data schema mismatches, dependency drift, state management complexity, and model interface instability.
- The taxonomy was validated through a developer study involving 145 practitioners who suggested refinements. [self-03:E4]
  Excerpt: We then used Apriori-based association rule mining to identify relationships among faults, symptoms, and root causes, and validated the taxonomy through a developer study with 145 practitioners.

## Evidence table

| source | ref | status | events | link |
| --- | --- | --- | --- | --- |
| paper-01 | arXiv:2302.04761 | ok | 3 | https://arxiv.org/abs/2302.04761 |
| paper-02 | arXiv:2305.15334 | ok | 4 | https://arxiv.org/abs/2305.15334 |
| paper-03 | arXiv:2307.16789 | ok | 4 | https://arxiv.org/abs/2307.16789 |
| self-01 | arXiv:2602.11304 | ok | 5 | https://arxiv.org/abs/2602.11304 |
| self-02 | arXiv:2605.02584 | ok | 5 | https://arxiv.org/abs/2605.02584 |
| self-03 | arXiv:2603.06847 | ok | 4 | https://arxiv.org/abs/2603.06847 |

## Conflicts and uncertainties

- No conflicts detected among the verified findings.

## Not fetched

All requested sources were fetched.

## Method note

- Model: groq
- Tool calls: 19
- Budget: {'max_minutes': 30, 'max_calls': 60, 'max_tokens': 120000, 'elapsed_minutes': 1.55, 'calls_used': 19, 'tokens_used': 24795}
- Sub-questions: What formal definitions and taxonomies have been proposed for measuring the reliability of LLM tool‑calling agents, and how do they distinguish between success, partial success, and failure?; How do different prompting and parsing designs (e.g., chain‑of‑thought vs. structured JSON schemas) affect the correctness and latency of tool execution in LLM agents?; Which benchmark suites and datasets (e.g., Toolformer, APIBench, MathQA‑Tool) are currently used to quantify tool‑calling success rates, and what quantitative results do they report on dominant error patterns?; What are the most frequently observed failure modes of LLM tool‑calling agents—such as hallucinated arguments, incorrect API signatures, or timeout errors—and how are they statistically distributed across tasks?; What mitigation techniques (e.g., self‑verification, constrained decoding, external validators, reinforcement‑learning from human feedback) have been experimentally shown to reduce the incidence of the dominant failure modes?
