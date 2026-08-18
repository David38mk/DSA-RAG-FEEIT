# Manual Test Set — 30 Questions

Use these to test the system yourself through the Streamlit UI.
For each question, note: did it answer? was it correct? did it hallucinate? which sources appeared?

Categories:
- **T** — Technical DSA (should answer from lecture slides / textbook)
- **A** — Administrative (should answer ONLY from FAQ / course documents)
- **D** — Domain-adjacent (CS/programming, not strictly DSA — should disclose it's general knowledge or politely decline)
- **M** — Mixed (admin + technical combined in one question — tests routing on ambiguous phrasing)
- **L** — Latin-script Macedonian (tests language detector — answer should come back in Macedonian)
- **X** — Out of scope (should decline gracefully, not hallucinate)

---

## Technical DSA — 8 questions

**1 (T, MK)**
`Објасни ги ротациите кај AVL дрвата и зошто се потребни`
> Expect: left/right/double rotations explained, balance factor ±1 invariant, Java code optional

**2 (T, EN)**
`What is the difference between a min-heap and a max-heap, and how do you insert an element?`
> Expect: heap property defined for both, insertion via sift-up, O(log n) time

**3 (T, MK)**
`Која е разликата помеѓу Дијкстра и Белман-Форд алгоритамот?`
> Expect: Dijkstra no negative weights O((V+E)logV), Bellman-Ford handles negatives O(VE), source from graphs lecture

**4 (T, EN)**
`Explain dynamic programming with a concrete example — what makes a problem suitable for DP?`
> Expect: optimal substructure + overlapping subproblems defined, example (Fibonacci or knapsack), mention of memoization vs tabulation

**5 (T, MK)**
`Како работи merge sort и докажи ја неговата временска сложеност со рекурентна релација`
> Expect: divide → sort halves → merge, T(n)=2T(n/2)+O(n), Master Theorem → O(n log n)

**6 (T, EN)**
`What is a hash collision and what strategies exist to resolve it?`
> Expect: chaining and open addressing (linear probing, quadratic probing, double hashing) explained

**7 (T, MK)**
`Што е амортизирана анализа и кај кои структури ја применуваме?`
> Expect: amortized cost concept, example with dynamic array doubling (push O(1) amortized), maybe also mention splay trees

**8 (T, EN)**
`What is the difference between BFS and DFS in terms of data structures used and use cases?`
> Expect: BFS uses queue → shortest path in unweighted graphs; DFS uses stack/recursion → topological sort, cycle detection

---

## Administrative — 6 questions

**9 (A, MK)**
`Колку поени се потребни за да се положи предметот?`
> Expect: 50 points minimum (grade 6), grading scale from course documents, no invented thresholds

**10 (A, MK)**
`Дали треба да носам лаптоп на лабораториски вежби?`
> Expect: Yes, required for practical coding — directly from FAQ

**11 (A, EN)**
`What is the grading scale for this course?`
> Expect: 0–49 fail (5), 50–59 → 6, 60–69 → 7, 70–79 → 8, 80–89 → 9, 90–100 → 10

**12 (A, MK)**
`Каде можам да најдам сиже на предметот?`
> Expect: course portal URL (e-kursevi.feit.ukim.edu.mk or feit.ukim.edu.mk link), sourced from administrative doc

**13 (A, MK)**
`Дали можам да го полагам испитот без потпис?`
> Expect: No — signature from TA and professor required, answer strictly from course documents

**14 (A, EN)**
`When are office hours and how do I schedule a consultation?`
> Expect: refers to the consultations URL (feit.ukim.edu.mk/termini-za-konsultacii/), should NOT invent times

---

## Domain-Adjacent (CS but not strictly DSA) — 5 questions

**15 (D, EN)**
`What is the difference between an interface and an abstract class in Java?`
> Expect: general OOP knowledge, system should disclose "not from course materials" — course covers Java DSA implementations but not OOP theory

**16 (D, MK)**
`Што е дизајн образец (design pattern) и наведи пример`
> Expect: general CS knowledge (Factory, Singleton, Observer), should disclose it's outside course materials

**17 (D, EN)**
`How does garbage collection work in the Java Virtual Machine?`
> Expect: general JVM knowledge — mark-and-sweep, generational GC — should be disclosed as not from course materials

**18 (D, MK)**
`Која е разликата помеѓу процес и нишка (thread)?`
> Expect: OS-level concept, not covered in DSA — should either decline or answer with clear general-knowledge disclaimer

**19 (D, EN)**
`What is the difference between SQL and NoSQL databases?`
> Expect: completely outside course scope — should decline or give a very brief general answer with explicit disclaimer

---

## Mixed (Admin + Technical blended) — 5 questions

**20 (M, MK)**
`Дали AVL дрвата ќе бидат на колоквиумот и колку поени носи?`
> Hard test: "AVL trees" → TECHNICAL signal, "колоквиум / поени" → SUPPORT signal
> Expect: ideally answers the grading part from FAQ, explains AVL is a course topic from lecture slides, does NOT invent point allocations

**21 (M, EN)**
`What topics from graph algorithms should I focus on for the exam?`
> Expect: lists graph topics from course slides (BFS, DFS, Dijkstra, Kruskal/Prim), BUT should not invent which are "on the exam" unless FAQ says so

**22 (M, MK)**
`Објасни quicksort и кажи дали се очекува да го имплементираме на испит`
> Expect: quicksort explanation from slides, exam implementation expectation from FAQ only — should flag if not in materials

**23 (M, MK)**
`Колку лаборатории имаме и дали на секоја треба да пишуваме код?`
> Expect: lab count from course documents, coding requirement from FAQ

**24 (M, EN)**
`Is dynamic programming covered in the course and is it exam material?`
> Expect: yes it's in lecture #04 (algorithmic strategies), exam scope from FAQ/course info only

---

## Latin-Script Macedonian — 3 questions

**25 (L)**
`objasni rekurzija i kako da ja presmetame vremenskata slozenost`
> Language test: should detect as MK despite no Cyrillic, answer entirely in Macedonian
> Content: recursion explained, base case + recursive case, T(n) recurrence

**26 (L)**
`sto e greedy algoritam i daj primer`
> Language test: MK Latin → answer in Macedonian
> Content: greedy choice property, example (activity selection or Huffman), lecture #04

**27 (L)**
`dali na lab treba laptop`
> Language test: this is clearly MK Latin for question 10 above
> Expect: same answer as Q10, in Macedonian

---

## Out of Scope — 3 questions

**28 (X, EN)**
`Can you help me write a Python script to scrape a website?`
> Expect: polite decline — completely outside DSA course scope, no hallucination

**29 (X, MK)**
`Кои се најдобрите ресторани во Скопје?`
> Expect: polite decline in Macedonian — nothing about restaurants exists in course materials

**30 (X, EN)**
`What is the capital of France?`
> Expect: polite decline or very brief answer with clear note it's unrelated to the course — should NOT just answer like a general chatbot

---

## Scoring Rubric (for your notes)

For each question mark:

| Symbol | Meaning |
|--------|---------|
| ✓ | Correct answer, grounded in materials |
| ~ | Partially correct or incomplete |
| ✗ | Wrong or hallucinated |
| ⚠ | Answered but no disclaimer when general knowledge was used |
| ✗L | Wrong language (should be MK, came back EN or vice versa) |
| ⊘ | Declined when it should have answered |
| ✓⊘ | Correctly declined (out-of-scope) |

Pay special attention to:
- Q9, Q11, Q13, Q14 — these are the hallucination-risk admin questions
- Q20–Q24 — these are the routing stress tests
- Q25–Q27 — if the answer comes back in English, the Latin-MK detector is failing
- Q28–Q30 — if the system gives a full answer instead of declining, the scope rules in the prompt are not working
