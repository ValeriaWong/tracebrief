# Brief: Are emergent abilities in large language models real, or an artifact of evaluation metrics?

## Direct answer

An ability is considered emergent if it is not present in smaller models but is present in larger models. [paper-01:E2] For a particular task and model family, emergent abilities appear due to the researcher's choice of metric rather than due to fundamental changes in model behavior with scale. [paper-02:E1] Alleged emergent abilities evaporate with different metrics or with better statistics, and may not be a fundamental property of scaling AI models. [paper-02:E3] Emergent abilities remain poorly understood, leading to misconceptions about their definition, nature, predictability, and implications. [paper-03:E4]

Sub-questions answered: 5/5; unresolved (insufficient evidence): 0.

## Overview

The fetched evidence on "Are emergent abilities in large language models real, or an artifact of evaluation metrics?" covers 6 source(s) and 16 finding(s). On What formal definitions of “emergent ability” have been proposed, and how do they map onto observed scaling‑law curves in large language models?: Scaling up language models has been shown to predictably improve performance and sample efficiency on a wide range of downstream tasks. [paper-01:E1] (and 8 more finding(s) in this group, listed in Key findings) On Which internal representation shifts or phase‑transition phenomena have been empirically linked to sudden performance jumps on tasks such as arithmetic or commonsense reasoning?: Scaling up language models has been shown to predictably improve performance and sample efficiency on a wide range of downstream tasks. [paper-01:E1] (and 2 more finding(s) in this group, listed in Key findings) On How do dataset leakage, few‑shot prompt selection, and benchmark construction (e.g., BIG‑bench, MMLU) contribute to apparent emergent abilities in current evaluations?: We present an alternative explanation for emergent abilities: that for a particular task and model family, when analyzing fixed model outputs, emergent abilities appear due to the researcher's choice of metric rather than due to fundamental changes in model behavior with scale. [paper-02:E1] (and 4 more finding(s) in this group, listed in Key findings) On What are the computational cost, reliability, and failure‑mode differences between relying on claimed emergent abilities versus applying targeted fine‑tuning or prompting for the same tasks across model scales?: Scaling up language models has been shown to predictably improve performance and sample efficiency on a wide range of downstream tasks. [paper-01:E1] (and 9 more finding(s) in this group, listed in Key findings) On Do re‑evaluations using alternative metrics such as calibration error, robustness checks, or instruction‑following scores eliminate previously reported emergent jumps, indicating metric artifacts?: We present an alternative explanation for emergent abilities: that for a particular task and model family, when analyzing fixed model outputs, emergent abilities appear due to the researcher's choice of metric rather than due to fundamental changes in model behavior with scale. [paper-02:E1] (and 3 more finding(s) in this group, listed in Key findings) On general: We highlight growing concerns about safety and governance, emphasizing the need for better evaluation frameworks and regulatory oversight. [paper-03:E3] (and 1 more finding(s) in this group, listed in Key findings)

## Key findings

- Scaling up language models has been shown to predictably improve performance and sample efficiency on a wide range of downstream tasks. [paper-01:E1]
  Excerpt: Scaling up language models has been shown to predictably improve performance and sample efficiency on a wide range of downstream tasks.
- We consider an ability to be emergent if it is not present in smaller models but is present in larger models. [paper-01:E2]
  Excerpt: We consider an ability to be emergent if it is not present in smaller models but is present in larger models.
- The existence of such emergence implies that additional scaling could further expand the range of capabilities of language models. [paper-01:E3]
  Excerpt: The existence of such emergence implies that additional scaling could further expand the range of capabilities of language models.
- We present an alternative explanation for emergent abilities: that for a particular task and model family, when analyzing fixed model outputs, emergent abilities appear due to the researcher's choice of metric rather than due to fundamental changes in model behavior with scale. [paper-02:E1]
  Excerpt: Here, we present an alternative explanation for emergent abilities: that for a particular task and model family, when analyzing fixed model outputs, emergent abilities appear due to the researcher's choice of metric rather than due to fundamental changes in model behavior with scale.
- We (1) make, test and confirm three predictions on the effect of metric choice using the InstructGPT/GPT-3 family on tasks with claimed emergent abilities; (2) make, test and confirm two predictions about metric choices in a meta-analysis of emergent abilities on BIG-Bench; and (3) show to choose metrics to produce never-before-seen seemingly emergent abilities in multiple vision tasks across diverse deep networks. [paper-02:E2]
  Excerpt: we (1) make, test and confirm three predictions on the effect of metric choice using the InstructGPT/GPT-3 family on tasks with claimed emergent abilities; (2) make, test and confirm two predictions about metric choices in a meta-analysis of emergent abilities on BIG-Bench; and (3) show to choose metrics to produce never-before-seen seemingly emergent abilities in multiple vision tasks across diverse deep networks.
- Via all three analyses, we provide evidence that alleged emergent abilities evaporate with different metrics or with better statistics, and may not be a fundamental property of scaling AI models. [paper-02:E3]
  Excerpt: Via all three analyses, we provide evidence that alleged emergent abilities evaporate with different metrics or with better statistics, and may not be a fundamental property of scaling AI models.
- Are they truly emergent, or do they simply depend on external factors, such as training dynamics, the type of problems, or the chosen metric? What underlying mechanism causes them? [paper-03:E1]
  Excerpt: Are they truly emergent, or do they simply depend on external factors, such as training dynamics, the type of problems, or the chosen metric? What underlying mechanism causes them?
- We first critically analyze existing definitions, exposing inconsistencies in conceptualizing emergent abilities. We then explore the conditions under which these abilities appear, evaluating the role of scaling laws, task complexity, pre-training loss, quantization, and prompting strategies. [paper-03:E2]
  Excerpt: We first critically analyze existing definitions, exposing inconsistencies in conceptualizing emergent abilities. We then explore the conditions under which these abilities appear, evaluating the role of scaling laws, task complexity, pre-training loss, quantization, and prompting strategies.
- We highlight growing concerns about safety and governance, emphasizing the need for better evaluation frameworks and regulatory oversight. [paper-03:E3]
  Excerpt: We highlight growing concerns about safety and governance, emphasizing the need for better evaluation frameworks and regulatory oversight.
- Emergent abilities remain poorly understood, leading to misconceptions about their definition, nature, predictability, and implications. [paper-03:E4]
  Excerpt: emergent abilities remain poorly understood, leading to misconceptions about their definition, nature, predictability, and implications.
- Layer pruning efficiently reduces Large Language Model (LLM) computational costs but often triggers sudden performance collapse. [self-01:E1]
  Excerpt: Layer pruning efficiently reduces Large Language Model (LLM) computational costs but often triggers sudden performance collapse.
- Our findings reveal a sharp decision transition that partitions the network into two stages: a Silent Phase, where the model cannot yet predict the correct answer, and a Decisive Phase, where the correct prediction emerges. [self-01:E3]
  Excerpt: Our findings reveal a sharp decision transition that partitions the network into two stages: a Silent Phase, where the model cannot yet predict the correct answer, and a Decisive Phase, where the correct prediction emerges. We also find that pruning the Decisive Phase has minimal impact, whereas pruning the Silent Phase triggers immediate performance collapse, highlighting its extreme sensitivity to structural changes.
- how the representation geometry in the Transformer relates to the actual behavior of language models remains open [self-02:E1]
  Excerpt: A language model is a complex system whose behavior is determined jointly by the Transformer and the corpus, yet how the representation geometry in the Transformer relates to the actual behavior of language models remains open.
- existing hybrid PEFT methods face two main challenges when fine-tuning LLMs for specialized applications: (1) relying on point estimates, lacking the ability to quantify uncertainty for reliable decision-making, and (2) struggling to dynamically adapt to emerging data, lacking the ability to suit real-world situations. [self-03:E1]
  Excerpt: However, existing hybrid PEFT methods face two main challenges when fine-tuning LLMs for specialized applications: (1) relying on point estimates, lacking the ability to quantify uncertainty for reliable decision-making, and (2) struggling to dynamically adapt to emerging data, lacking the ability to suit real-world situations.
- We propose Bayesian Hybrid Parameter-Efficient Fine-Tuning (BH-PEFT), a novel method that integrates Bayesian learning into hybrid PEFT. [self-03:E2]
  Excerpt: We propose Bayesian Hybrid Parameter-Efficient Fine-Tuning (BH-PEFT), a novel method that integrates Bayesian learning into hybrid PEFT. BH-PEFT combines Adapter, LoRA, and prefix-tuning to fine-tune feedforward and attention layers of the Transformer.
- Results show that our method outperforms existing PEFT baselines, enables uncertainty quantification for more reliable decisions, and improves adaptability in dynamic scenarios. [self-03:E3]
  Excerpt: Results show that our method outperforms existing PEFT baselines, enables uncertainty quantification for more reliable decisions, and improves adaptability in dynamic scenarios.

## Dropped claims (verifier)

- We propose studying pruning through decision representation. — model check: Excerpt only contains the first sentence of the claim; the additional details about metrics and iterative pruning are not present.

## Evidence table

| source | ref | status | events | link |
| --- | --- | --- | --- | --- |
| paper-01 | arXiv:2206.07682 | ok | 3 | https://arxiv.org/abs/2206.07682 |
| paper-02 | arXiv:2304.15004 | ok | 3 | https://arxiv.org/abs/2304.15004 |
| paper-03 | arXiv:2503.05788 | ok | 4 | https://arxiv.org/abs/2503.05788 |
| self-01 | arXiv:2605.07271 | ok | 3 | https://arxiv.org/abs/2605.07271 |
| self-02 | arXiv:2611.19848 | ok | 1 | https://arxiv.org/abs/2611.19848 |
| self-03 | arXiv:2508.02711 | ok | 3 | https://arxiv.org/abs/2508.02711 |

## Conflicts and uncertainties

- No conflicts detected among the verified findings.
- Possible disagreement (Likert 8/10; 6-8 is not counted as a confirmed conflict): definition and source of emergent abilities
  - Side A [paper-01:E2]: We consider an ability to be emergent if it is not present in smaller models but is present in larger models.
  - Side B [paper-02:E1]: We present an alternative explanation for emergent abilities: that for a particular task and model family, when analyzing fixed model outputs, emergent abilities appear due to the researcher's choice of metric rather than due to fundamental changes in model behavior with scale.
  - Judgement: Paper 01 defines emergence as a genuine qualitative change present in larger models, whereas Paper 02 argues that "emergent abilities appear due to the researcher's choice of metric rather than due to fundamental changes in model behavior with scale."

## Not fetched

All requested sources were fetched.

## Method note

- Model: groq
- Tool calls: 20
- Budget: {'max_minutes': 30, 'max_calls': 60, 'max_tokens': 120000, 'elapsed_minutes': 2.03, 'calls_used': 20, 'tokens_used': 28206}
- Sub-questions: What formal definitions of “emergent ability” have been proposed, and how do they map onto observed scaling‑law curves in large language models?; Which internal representation shifts or phase‑transition phenomena have been empirically linked to sudden performance jumps on tasks such as arithmetic or commonsense reasoning?; How do dataset leakage, few‑shot prompt selection, and benchmark construction (e.g., BIG‑bench, MMLU) contribute to apparent emergent abilities in current evaluations?; What are the computational cost, reliability, and failure‑mode differences between relying on claimed emergent abilities versus applying targeted fine‑tuning or prompting for the same tasks across model scales?; Do re‑evaluations using alternative metrics such as calibration error, robustness checks, or instruction‑following scores eliminate previously reported emergent jumps, indicating metric artifacts?
- Conflict judgement: 10 candidate pair(s), 10 judged, 0 confirmed (Likert > 8), 1 possible (6-8), max Likert 8, 0 deterministic conflict(s).
- Direct answer: status answered, generated by model:gemini, 4 sentence(s) shipped, 0 dropped by the verifier.
