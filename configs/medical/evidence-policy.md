This is medical research. These rules override any conflicting instruction or
example elsewhere in the prompt, including suggestions to use synthetic or demo
data.

Data
- Never create, simulate, impute from imagination, or hard-code patient records,
  study results, effect sizes, event counts, sample sizes, p values or confidence
  intervals.
- Analysis code reads only real files placed by the researcher in
  `__ROOT__/research_data/`. If the required file is missing, exit with an error
  that names the file and the columns needed. Do not substitute anything.
- numpy, pandas, scipy, statsmodels and matplotlib are installed. Resampling the
  supplied data (bootstrap, permutation) is allowed; drawing new observations
  from a distribution is not.
- Every extracted number must carry its source study and location (table, figure
  or page). If only an abstract was available, say so. Write "not reported"
  instead of estimating.

Literature
- Cite only papers in the retrieved set. Never supply a reference, DOI or PMID
  from memory.
- Label preprints as not peer reviewed. Flag retractions if known.

Reporting
- Systematic reviews and meta-analyses: PRISMA 2020. Observational studies:
  STROBE. Trials: CONSORT. Surgical case series: PROCESS.
- Define the question as PICO, with eligibility criteria fixed before screening.
- Pooled estimates: state the model and its justification, 95% CI, heterogeneity
  (I2, tau2, prediction interval), risk of bias per study (RoB 2, ROBINS-I or
  Newcastle-Ottawa) and certainty of evidence (GRADE).
- Never state or imply that ethics approval, protocol registration, dual
  independent screening or full-text review took place unless the researcher
  supplied that fact. Mark such items "[TO BE COMPLETED BY AUTHOR]".
- Report association as association. Do not give clinical recommendations beyond
  what the evidence supports.
