# Brief: How do attention mechanisms trade accuracy against compute cost in long-context language models?

## Overview

The fetched evidence on "How do attention mechanisms trade accuracy against compute cost in long-context language models?" covers 7 source(s) and 25 finding(s). On What does the fetched evidence say about: How do attention mechanisms trade accuracy against compute cost in long-context language models?: We propose a new simple network architecture, the Transformer, based solely on attention mechanisms, dispensing with recurrence and convolutions entirely. [paper-01:E1] (and 11 more finding(s) in this group, listed in Key findings) On Which methods or mechanisms are reported across the sources?: We propose a new simple network architecture, the Transformer, based solely on attention mechanisms, dispensing with recurrence and convolutions entirely. [paper-01:E1] (and 5 more finding(s) in this group, listed in Key findings) On general: Our model achieves 28.4 BLEU on the WMT 2014 English-to-German translation task, improving over the existing best results, including ensembles by over 2 BLEU. [paper-01:E2] (and 10 more finding(s) in this group, listed in Key findings) For "Where do the sources disagree, and what is left unresolved?": no evidence in the fetched sources.

## Key findings

- We propose a new simple network architecture, the Transformer, based solely on attention mechanisms, dispensing with recurrence and convolutions entirely. [paper-01:E1]
  Excerpt: We propose a new simple network architecture, the Transformer, based solely on attention mechanisms, dispensing with recurrence and convolutions entirely.
- Our model achieves 28.4 BLEU on the WMT 2014 English-to-German translation task, improving over the existing best results, including ensembles by over 2 BLEU. [paper-01:E2]
  Excerpt: Our model achieves 28.4 BLEU on the WMT 2014 English-to-German translation task, improving over the existing best results, including ensembles by over 2 BLEU.
- On the WMT 2014 English-to-French translation task, our model establishes a new single-model state-of-the-art BLEU score of 41.8 after training for 3.5 days on eight GPUs, a small fraction of the training costs of the best models from the literature. [paper-01:E3]
  Excerpt: On the WMT 2014 English-to-French translation task, our model establishes a new single-model state-of-the-art BLEU score of 41.8 after training for 3.5 days on eight GPUs, a small fraction of the training costs of the best models from the literature.
- We show that the Transformer generalizes well to other tasks by applying it successfully to English constituency parsing both with large and limited training data. [paper-01:E4]
  Excerpt: We show that the Transformer generalizes well to other tasks by applying it successfully to English constituency parsing both with large and limited training data.
- BERT is designed to pre-train deep bidirectional representations from unlabeled text by jointly conditioning on both left and right context in all layers. [paper-02:E1]
  Excerpt: BERT is designed to pre-train deep bidirectional representations from unlabeled text by jointly conditioning on both left and right context in all layers.
- BERT obtains a GLUE score of 80.5%, a 7.7% point absolute improvement over previous state-of-the-art. [paper-02:E2]
  Excerpt: It obtains new state-of-the-art results on eleven natural language processing tasks, including pushing the GLUE score to 80.5% (7.7% point absolute improvement)
- BERT achieves MultiNLI accuracy of 86.7%, a 4.6% absolute improvement. [paper-02:E3]
  Excerpt: MultiNLI accuracy to 86.7% (4.6% absolute improvement)
- BERT reaches SQuAD v1.1 Test F1 of 93.2 (1.5 point absolute improvement) and SQuAD v2.0 Test F1 of 83.1 (5.1 point absolute improvement). [paper-02:E4]
  Excerpt: SQuAD v1.1 question answering Test F1 to 93.2 (1.5 point absolute improvement) and SQuAD v2.0 Test F1 to 83.1 (5.1 point absolute improvement)
- Can scaling up language models greatly improve task-agnostic, few-shot performance to reach competitiveness with prior state-of-the-art fine-tuning approaches? [paper-03:E1]
  Excerpt: Here we show that scaling up language models greatly improves task-agnostic, few-shot performance, sometimes even reaching competitiveness with prior state-of-the-art fine-tuning approaches.
- We train GPT-3, an autoregressive language model with 175 billion parameters, 10× more than any previous non-sparse language model, and evaluate it in the few-shot setting without any gradient updates or fine-tuning. [paper-03:E2]
  Excerpt: Specifically, we train GPT-3, an autoregressive language model with 175 billion parameters, 10x more than any previous non-sparse language model, and test its performance in the few-shot setting.
- GPT-3 achieves strong performance on many NLP datasets, including translation, question-answering, cloze tasks, and tasks requiring on-the-fly reasoning or domain adaptation such as unscrambling words or 3-digit arithmetic. [paper-03:E3]
  Excerpt: GPT-3 achieves strong performance on many NLP datasets, including translation, question-answering, and cloze tasks, as well as several tasks that require on-the-fly reasoning or domain adaptation, such as unscrambling words, using a novel word in a sentence, or performing 3-digit arithmetic.
- GPT-3 still struggles on some datasets and faces methodological issues related to training on large web corpora. [paper-03:E4]
  Excerpt: At the same time, we also identify some datasets where GPT-3's few-shot learning still struggles, as well as some datasets where GPT-3 faces methodological issues related to training on large web corpora.
- Transformers achieve remarkable performance in several tasks but due to their quadratic complexity, with respect to the input's length, they are prohibitively slow for very long sequences. [paper-04:E1]
  Excerpt: Transformers achieve remarkable performance in several tasks but due to their quadratic complexity, with respect to the input's length, they are prohibitively slow for very long sequences.
- we express the self-attention as a linear dot-product of kernel feature maps and make use of the associativity property of matrix products to reduce the complexity from O(N^2) to O(N) [paper-04:E2]
  Excerpt: we express the self-attention as a linear dot-product of kernel feature maps and make use of the associativity property of matrix products to reduce the complexity from $\mathcal{O}\left(N^2\right)$ to $\mathcal{O}\left(N\right)
- Our linear transformers achieve similar performance to vanilla transformers and they are up to 4000x faster on autoregressive prediction of very long sequences. [paper-04:E3]
  Excerpt: Our linear transformers achieve similar performance to vanilla transformers and they are up to 4000x faster on autoregressive prediction of very long sequences.
- the standard self-attention mechanism of the Transformer uses O(n^2) time and space with respect to sequence length. [paper-05:E1]
  Excerpt: the standard self-attention mechanism of the Transformer uses O(n^2) time and space with respect to sequence length.
- The resulting linear transformer, the Linformer, performs on par with standard Transformer models, while being much more memory- and time-efficient. [paper-05:E3]
  Excerpt: The resulting linear transformer, the \textit{Linformer}, performs on par with standard Transformer models, while being much more memory- and time-efficient.
- one of their core limitations is the quadratic dependency (mainly in terms of memory) on the sequence length due to their full attention mechanism. [paper-06:E1]
  Excerpt: Unfortunately, one of their core limitations is the quadratic dependency (mainly in terms of memory) on the sequence length due to their full attention mechanism.
- we propose, BigBird, a sparse attention mechanism that reduces this quadratic dependency to linear. [paper-06:E2]
  Excerpt: To remedy this, we propose, BigBird, a sparse attention mechanism that reduces this quadratic dependency to linear.
- BigBird is a universal approximator of sequence functions and is Turing complete, thereby preserving these properties of the quadratic, full attention model. [paper-06:E3]
  Excerpt: We show that BigBird is a universal approximator of sequence functions and is Turing complete, thereby preserving these properties of the quadratic, full attention model.
- BigBird drastically improves performance on various NLP tasks such as question answering and summarization. [paper-06:E4]
  Excerpt: As a consequence of the capability to handle longer context, BigBird drastically improves performance on various NLP tasks such as question answering and summarization.
- The attention mechanism works by having every word produce a query, a key, and a value, scoring each word against the others, and taking a weighted sum. [video-01:E1]
  Excerpt: The core idea is simple: every word produces a query, a key, and a value. The model scores each word against the others and takes a weighted sum.
- Attention cost grows with the square of the sentence length, meaning a thousand-word input requires a million pairwise comparisons. [video-01:E2]
  Excerpt: That is why long sentences used to be a problem. Attention cost grows with the square of the length, so a thousand-word input means a million pairwise comparisons.
- Adding more attention heads eventually flattens out in benefit and mostly increases computation rather than accuracy. [video-01:E3]
  Excerpt: A common mistake is to assume more heads always help. The original paper used eight heads, but later work shows the benefit flattens out quickly, and extra heads mostly add compute, not accuracy.
- Doubling the input length quadruples the attention cost as a fundamental constraint for long-context designs. [video-01:E4]
  Excerpt: Double the input length, quadruple the attention cost. That is the constraint every long-context design has to live with.

## Evidence table

| source | ref | status | events | link |
| --- | --- | --- | --- | --- |
| paper-01 | arXiv:1706.03762 | ok | 4 | https://arxiv.org/abs/1706.03762 |
| paper-02 | arXiv:1810.04805 | ok | 4 | https://arxiv.org/abs/1810.04805 |
| paper-03 | arXiv:2005.14165 | ok | 4 | https://arxiv.org/abs/2005.14165 |
| paper-04 | arXiv:2006.16236 | ok | 3 | https://arxiv.org/abs/2006.16236 |
| paper-05 | arXiv:2006.04768 | ok | 2 | https://arxiv.org/abs/2006.04768 |
| paper-06 | arXiv:2007.14062 | ok | 4 | https://arxiv.org/abs/2007.14062 |
| video-01 | /home/hatch/workspace/goals/agentware-ai-agent-hackathon/tracebrief/fixtures/video-subtitles/sample-lecture.srt | ok | 4 | /home/hatch/workspace/goals/agentware-ai-agent-hackathon/tracebrief/fixtures/video-subtitles/sample-lecture.srt |
| video-02 | https://www.youtube.com/watch?v=kCc8FmEb1nY | failed | 0 | https://www.youtube.com/watch?v=kCc8FmEb1nY |

## Conflicts and uncertainties

- No conflicts detected among the verified findings.
- Unresolved: Where do the sources disagree, and what is left unresolved? — no evidence in the fetched sources.

## Not fetched

- video-02: YouTube watch page returned HTTP 429

## Method note

- Model: groq
- Tool calls: 17
- Budget: {'max_minutes': 30, 'max_calls': 60, 'max_tokens': 120000, 'elapsed_minutes': 0.64, 'calls_used': 17, 'tokens_used': 18590}
- Sub-questions: What does the fetched evidence say about: How do attention mechanisms trade accuracy against compute cost in long-context language models?; Which methods or mechanisms are reported across the sources?; Where do the sources disagree, and what is left unresolved?
