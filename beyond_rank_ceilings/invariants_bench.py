#!/usr/bin/env python3
"""Pre-standardization structural invariant prototype (L2a, L2b, L3a).

Pure Python 3.8+, zero dependencies, exact finite-field and rational arithmetic.
Designed as a sibling prototype to generator_induced_invariants/diagnostics/design_matrix_rank.py
without modifying the deposited L1 tool.

Layers implemented:
  L2a  Code Schur-square rank (primal and dual) + GRS visibility sweep.
  L2b  MQ polar-pencil invariant (exact Hessenberg charpoly + exact polynomial sqrt)
       + Oil-and-Vinegar phase-transition sweep (v < o, v = o, v > o).
  L3a  Ring invariant-subspace detector + exact DP noise-masking gate (Remark 1):
       weak Ring-LWE root-order sweep, Peikert error-width sweep, and full
       FIPS 203 ML-KEM-shaped control (X^256 + 1 mod 3329, eta = 2).

Run:
  python3 invariants_bench.py --self-test        # run every check, print tables and the file's SHA-256
  python3 invariants_bench.py --latex-tables     # print the paper's Tables 1-3 as LaTeX tabulars
  python3 invariants_bench.py --latex-tables DIR # write them to DIR/table{1,2,3}.tex
"""

from dataclasses import dataclass, field
from fractions import Fraction
import math
import hashlib
import os
import random
import sys
import time
from typing import Dict, List, Optional, Sequence, Tuple


# ---------------------------------------------------------------------------
# Unified verdict record
# ---------------------------------------------------------------------------

@dataclass
class CheckResult:
    layer: str
    target: str
    verdict: str  # "PASS", "FAIL", "MASKED_INVARIANT", "WEAK_PARAMS"
    metrics: Dict[str, object] = field(default_factory=dict)
    notes: str = ""


# ---------------------------------------------------------------------------
# Exact F_q linear algebra
# ---------------------------------------------------------------------------

def fq_rref(rows: Sequence[Sequence[int]], ncols: int, p: int) -> Tuple[List[List[int]], List[int]]:
    """Reduced row echelon form over F_p. Returns (rref_rows, pivot_cols)."""
    mat = [[x % p for x in row] for row in rows]
    nrows = len(mat)
    pivots: List[int] = []
    r = 0
    for c in range(ncols):
        if r >= nrows:
            break
        piv = None
        for i in range(r, nrows):
            if mat[i][c] != 0:
                piv = i
                break
        if piv is None:
            continue
        if piv != r:
            mat[r], mat[piv] = mat[piv], mat[r]
        inv = pow(mat[r][c], -1, p)
        row_r = mat[r]
        if inv != 1:
            for j in range(c, ncols):
                row_r[j] = (row_r[j] * inv) % p
        for i in range(nrows):
            if i != r and mat[i][c] != 0:
                factor = mat[i][c]
                row_i = mat[i]
                for j in range(c, ncols):
                    row_i[j] = (row_i[j] - factor * row_r[j]) % p
        pivots.append(c)
        r += 1
    return mat[:len(pivots)], pivots


def fq_rank(rows: Sequence[Sequence[int]], ncols: int, p: int) -> int:
    """Exact rank over F_p (forward elimination only)."""
    mat = [[x % p for x in row] for row in rows]
    nrows = len(mat)
    r = 0
    for c in range(ncols):
        if r >= nrows:
            break
        piv = None
        for i in range(r, nrows):
            if mat[i][c] != 0:
                piv = i
                break
        if piv is None:
            continue
        if piv != r:
            mat[r], mat[piv] = mat[piv], mat[r]
        inv = pow(mat[r][c], -1, p)
        row_r = mat[r]
        for i in range(r + 1, nrows):
            if mat[i][c] != 0:
                factor = (mat[i][c] * inv) % p
                row_i = mat[i]
                for j in range(c + 1, ncols):
                    row_i[j] = (row_i[j] - factor * row_r[j]) % p
                row_i[c] = 0
        r += 1
    return r


def fq_nullspace(rows: Sequence[Sequence[int]], ncols: int, p: int) -> List[List[int]]:
    """Return a basis for the right nullspace {v : M v = 0} over F_p."""
    rref_rows, pivots = fq_rref(rows, ncols, p)
    pivot_set = set(pivots)
    free_cols = [c for c in range(ncols) if c not in pivot_set]
    basis: List[List[int]] = []
    for fc in free_cols:
        vec = [0] * ncols
        vec[fc] = 1
        for row_idx, pc in enumerate(pivots):
            vec[pc] = (-rref_rows[row_idx][fc]) % p
        basis.append(vec)
    return basis


def fq_mat_mul(A: Sequence[Sequence[int]], B: Sequence[Sequence[int]], p: int) -> List[List[int]]:
    """Exact matrix multiplication over F_p."""
    m = len(A)
    k = len(B)
    n = len(B[0]) if k else 0
    Bt = [[B[r][c] % p for r in range(k)] for c in range(n)]
    out: List[List[int]] = []
    for i in range(m):
        row_a = A[i]
        out.append([sum(row_a[t] * Bt[j][t] for t in range(k)) % p for j in range(n)])
    return out


def fq_mat_transpose(A: Sequence[Sequence[int]]) -> List[List[int]]:
    if not A:
        return []
    return [[A[r][c] for r in range(len(A))] for c in range(len(A[0]))]


def fq_mat_inv(A: Sequence[Sequence[int]], p: int) -> Optional[List[List[int]]]:
    """Exact matrix inverse over F_p, or None if singular."""
    n = len(A)
    aug = [
        [A[i][j] % p for j in range(n)] + [1 if j == i else 0 for j in range(n)]
        for i in range(n)
    ]
    rref_rows, pivots = fq_rref(aug, 2 * n, p)
    if len(pivots) < n or pivots[:n] != list(range(n)):
        return None
    return [row[n:] for row in rref_rows]


# ---------------------------------------------------------------------------
# Exact F_q[X] polynomial arithmetic & Hessenberg characteristic polynomial
# ---------------------------------------------------------------------------

def poly_trim(a: List[int]) -> List[int]:
    while a and a[-1] == 0:
        a.pop()
    return a


def poly_sub(a: Sequence[int], b: Sequence[int], p: int) -> List[int]:
    n = max(len(a), len(b))
    res = [((a[i] if i < len(a) else 0) - (b[i] if i < len(b) else 0)) % p for i in range(n)]
    return poly_trim(res)


def poly_mul(a: Sequence[int], b: Sequence[int], p: int) -> List[int]:
    if not a or not b:
        return []
    res = [0] * (len(a) + len(b) - 1)
    for i, ca in enumerate(a):
        if ca == 0:
            continue
        for j, cb in enumerate(b):
            if cb:
                res[i + j] = (res[i + j] + ca * cb) % p
    return poly_trim(res)


def poly_divmod(a: Sequence[int], b: Sequence[int], p: int) -> Tuple[List[int], List[int]]:
    rem = poly_trim([x % p for x in a])
    div = poly_trim([x % p for x in b])
    if not div:
        raise ZeroDivisionError("polynomial division by zero")
    if len(rem) < len(div):
        return [], rem
    deg_b = len(div) - 1
    inv_lc = pow(div[-1], -1, p)
    q = [0] * (len(rem) - deg_b)
    while len(rem) >= len(div):
        shift = len(rem) - len(div)
        factor = (rem[-1] * inv_lc) % p
        q[shift] = factor
        for i, db in enumerate(div):
            if db:
                rem[shift + i] = (rem[shift + i] - factor * db) % p
        poly_trim(rem)
    return poly_trim(q), rem


def poly_mod(a: Sequence[int], b: Sequence[int], p: int) -> List[int]:
    return poly_divmod(a, b, p)[1]


def poly_gcd(a: Sequence[int], b: Sequence[int], p: int) -> List[int]:
    x = poly_trim([c % p for c in a])
    y = poly_trim([c % p for c in b])
    while y:
        x, y = y, poly_mod(x, y, p)
    if x:
        inv_lc = pow(x[-1], -1, p)
        x = [(c * inv_lc) % p for c in x]
    return x


def poly_deriv(a: Sequence[int], p: int) -> List[int]:
    if len(a) <= 1:
        return []
    return poly_trim([(i * a[i]) % p for i in range(1, len(a))])


def poly_powmod(base: Sequence[int], exp: int, mod: Sequence[int], p: int) -> List[int]:
    res = [1]
    b = poly_mod(base, mod, p)
    e = exp
    while e > 0:
        if e & 1:
            res = poly_mod(poly_mul(res, b, p), mod, p)
        e >>= 1
        if e:
            b = poly_mod(poly_mul(b, b, p), mod, p)
    return res


def poly_exact_sqrt(f: Sequence[int], p: int) -> Optional[List[int]]:
    """Return monic h with h(X)^2 == f(X) mod p, or None if f is not a square.

    Valid for any odd prime p and monic polynomial f.
    """
    if p <= 2:
        raise ValueError("poly_exact_sqrt requires an odd prime p")
    poly = poly_trim([c % p for c in f])
    if not poly or poly[-1] != 1 or (len(poly) - 1) % 2 != 0:
        return None
    m = (len(poly) - 1) // 2
    if m == 0:
        return [1]
    h = [0] * (m + 1)
    h[m] = 1
    inv2 = (p + 1) // 2
    for k in range(m - 1, -1, -1):
        s = 0
        for a in range(k + 1, m):
            s = (s + h[a] * h[m + k - a]) % p
        h[k] = ((poly[m + k] - s) * inv2) % p
    return h if poly_mul(h, h, p) == poly else None


def fq_charpoly(A: Sequence[Sequence[int]], p: int) -> List[int]:
    """Exact characteristic polynomial det(X*I - A) over F_p via Hessenberg reduction.

    Works over any prime field F_p (no p > n restriction). Low-degree-first output.
    """
    n = len(A)
    if n == 0:
        return [1]
    H = [[A[i][j] % p for j in range(n)] for i in range(n)]

    # Similarity reduction to upper Hessenberg form
    for k in range(n - 2):
        piv = None
        for i in range(k + 1, n):
            if H[i][k] != 0:
                piv = i
                break
        if piv is None:
            continue
        if piv != k + 1:
            H[k + 1], H[piv] = H[piv], H[k + 1]
            for row in H:
                row[k + 1], row[piv] = row[piv], row[k + 1]
        inv_h = pow(H[k + 1][k], -1, p)
        for i in range(k + 2, n):
            if H[i][k] == 0:
                continue
            factor = (H[i][k] * inv_h) % p
            row_i = H[i]
            row_k1 = H[k + 1]
            for j in range(k, n):
                row_i[j] = (row_i[j] - factor * row_k1[j]) % p
            for r in range(n):
                H[r][k + 1] = (H[r][k + 1] + factor * H[r][i]) % p

    # Exact recursive expansion along the last column of leading m x m submatrices
    polys: List[List[int]] = [[1]]
    for m in range(1, n + 1):
        r = m - 1
        prev = polys[r]
        pm = [0] * (m + 1)
        hrr = H[r][r]
        for d, c in enumerate(prev):
            pm[d + 1] = (pm[d + 1] + c) % p
            pm[d] = (pm[d] - hrr * c) % p
        sub_prod = 1
        for i in range(r - 1, -1, -1):
            sub_prod = (sub_prod * H[i + 1][i]) % p
            if sub_prod == 0:
                break
            coeff = (H[i][r] * sub_prod) % p
            if coeff:
                for d, c in enumerate(polys[i]):
                    pm[d] = (pm[d] - coeff * c) % p
        polys.append(poly_trim(pm))
    return polys[n]


def eval_poly_matrix(poly: Sequence[int], A: Sequence[Sequence[int]], p: int) -> List[List[int]]:
    """Evaluate poly(A) mod p using Horner's rule (used to verify Cayley-Hamilton)."""
    n = len(A)
    res = [[0] * n for _ in range(n)]
    for coeff in reversed(poly):
        res = fq_mat_mul(res, A, p)
        if coeff:
            for i in range(n):
                res[i][i] = (res[i][i] + coeff) % p
    return res


# ---------------------------------------------------------------------------
# L2a: Code Schur-square invariant (primal & dual)
# ---------------------------------------------------------------------------

def schur_square_rank(G: Sequence[Sequence[int]], n: int, q: int) -> Tuple[int, int]:
    """Return (rank(G^{*2}), generic_ceiling) for a k x n generator matrix over F_q."""
    k = len(G)
    sq_rows: List[List[int]] = []
    for i in range(k):
        gi = G[i]
        for j in range(i, k):
            gj = G[j]
            sq_rows.append([(gi[c] * gj[c]) % q for c in range(n)])
    ceiling = min(n, k * (k + 1) // 2)
    return fq_rank(sq_rows, n, q), ceiling


def check_schur_square(name: str, G: Sequence[Sequence[int]], n: int, q: int) -> CheckResult:
    """Check both primal C and dual C^perp for Schur-square rank deficiency."""
    primal_rank, primal_exp = schur_square_rank(G, n, q)
    H = fq_nullspace(G, n, q)
    dual_rank, dual_exp = schur_square_rank(H, n, q)
    primal_def = primal_rank < primal_exp
    dual_def = dual_rank < dual_exp
    verdict = "FAIL" if (primal_def or dual_def) else "PASS"
    return CheckResult(
        layer="L2a_schur_square",
        target=name,
        verdict=verdict,
        metrics={
            "n": n,
            "k": len(G),
            "primal_sq_rank": primal_rank,
            "primal_expected": primal_exp,
            "dual_sq_rank": dual_rank,
            "dual_expected": dual_exp,
        },
        notes=(
            "Deficiency on "
            + ("primal+dual" if primal_def and dual_def else ("primal" if primal_def else ("dual" if dual_def else "neither")))
        ),
    )


def make_grs_code(n: int, k: int, q: int, rng: random.Random) -> List[List[int]]:
    """Generalized Reed-Solomon [n, k] generator matrix over F_q (requires n <= q)."""
    assert n <= q
    eval_pts = rng.sample(range(q), n)
    multipliers = [rng.randrange(1, q) for _ in range(n)]
    G: List[List[int]] = []
    for i in range(k):
        G.append([(multipliers[j] * pow(eval_pts[j], i, q)) % q for j in range(n)])
    return G


def make_random_code(n: int, k: int, q: int, rng: random.Random) -> List[List[int]]:
    """Full-rank uniform random [n, k] generator matrix over F_q."""
    while True:
        G = [[rng.randrange(q) for _ in range(n)] for _ in range(k)]
        if fq_rank(G, n, q) == k:
            return G


# ---------------------------------------------------------------------------
# L2b: MQ polar-pencil invariant (Balanced OV vs. UOV vs. Random)
# ---------------------------------------------------------------------------

def make_ov_instance(
    o: int, v: int, m_eqs: int, q: int, rng: random.Random
) -> List[List[List[int]]]:
    """Generate m_eqs public symmetric polar matrices P_i = T^T F_i T for Oil-and-Vinegar.

    Secret basis puts o oil variables first and v vinegar variables second, so the
    top-left o x o block of F_i is identically zero.
    """
    n = o + v
    while True:
        T = [[rng.randrange(q) for _ in range(n)] for _ in range(n)]
        if fq_mat_inv(T, q) is not None:
            break
    Tt = fq_mat_transpose(T)

    public_mats: List[List[List[int]]] = []
    for _ in range(m_eqs):
        while True:
            F = [[0] * n for _ in range(n)]
            # Off-diagonal oil-vinegar blocks B and B^T
            for i in range(o):
                for j in range(o, n):
                    val = rng.randrange(q)
                    F[i][j] = val
                    F[j][i] = val
            # Bottom-right symmetric vinegar-vinegar block C
            for i in range(o, n):
                for j in range(i, n):
                    val = rng.randrange(q)
                    F[i][j] = val
                    F[j][i] = val
            # When v >= o, require generic non-singular secret forms; when v < o, rank <= 2v < n always
            if v < o or fq_rank(F, n, q) == n:
                break
        P = fq_mat_mul(Tt, fq_mat_mul(F, T, q), q)
        public_mats.append(P)
    return public_mats


def make_random_symmetric_mq(
    n: int, m_eqs: int, q: int, rng: random.Random
) -> List[List[List[int]]]:
    mats: List[List[List[int]]] = []
    for _ in range(m_eqs):
        while True:
            P = [[0] * n for _ in range(n)]
            for i in range(n):
                for j in range(i, n):
                    val = rng.randrange(q)
                    P[i][j] = val
                    P[j][i] = val
            if fq_rank(P, n, q) == n:
                break
        mats.append(P)
    return mats


def ks_extended_log2_cost(o: int, v: int, q: int) -> float:
    """log2 of the extended Kipnis-Shamir cost q^(v-o-1) * o^4 for v > o (Kipnis-Patarin-Goubin 1999)."""
    assert v > o
    return (v - o - 1) * math.log2(q) + 4 * math.log2(o)


def ks_extended_below_bar(o: int, v: int, q: int, security_bits: int) -> bool:
    """Exact integer test q^(v-o-1) * o^4 < 2^security_bits (no floating point in the verdict)."""
    assert v > o
    return q ** (v - o - 1) * o ** 4 < (1 << security_bits)


def check_mq_pencil(
    name: str,
    matrices: Sequence[Sequence[Sequence[int]]],
    q: int,
    max_pairs: int = 3,
    ov_shape: bool = False,
    security_bits: int = 128,
) -> CheckResult:
    """Check symmetric quadratic-form matrices for L1 rank collapse and L2b square-charpoly pencils.

    Odd prime q only. Over GF(2^k), as used by deployed UOV and MAYO, polar forms are alternating
    and every pencil has a square characteristic polynomial (the Pfaffian), so this test does not
    apply there.

    The pencil test sees Balanced OV (v = o) only. With ov_shape=True the caller declares the
    public parameters UOV-shaped (o = m = number of equations, v = n - m); a passing key then
    gets the extended Kipnis-Shamir cost, and the verdict is WEAK_PARAMS when that cost is below
    2^security_bits, compared in exact integers (log2 is computed for display only). This is a cost estimate, not a structural detection.
    ov_shape=True requires all m = o public equations to be passed, since o is taken as len(matrices).
    The cost is only the KPG99 extended Kipnis-Shamir bar, not a full UOV security estimate:
    modern intersection and MinRank attacks cost less, so passing it does not certify a key.
    """
    if q <= 2 or q % 2 == 0:
        raise ValueError("check_mq_pencil supports odd prime q only")
    n = len(matrices[0])
    ranks = [fq_rank(M, n, q) for M in matrices]
    min_rank = min(ranks)
    if min_rank < n:
        return CheckResult(
            layer="L2b_mq_pencil",
            target=name,
            verdict="FAIL",
            metrics={
                "n": n,
                "min_rank": min_rank,
                "caught_by": "L1_rank",
                "all_exact_square": None,
                "min_deg_gcd": None,
            },
            notes=f"Rank-deficient quadratic forms (min rank {min_rank} < {n}); caught before L2b.",
        )

    base_inv = fq_mat_inv(matrices[0], q)
    assert base_inv is not None
    tested = min(max_pairs, len(matrices) - 1)
    square_flags: List[bool] = []
    gcd_degs: List[int] = []
    for idx in range(1, 1 + tested):
        W = fq_mat_mul(base_inv, matrices[idx], q)
        chi = fq_charpoly(W, q)
        is_sq = poly_exact_sqrt(chi, q) is not None
        g = poly_gcd(chi, poly_deriv(chi, q), q)
        deg_g = len(g) - 1 if g else -1
        square_flags.append(is_sq)
        gcd_degs.append(deg_g)

    all_sq = bool(square_flags) and all(square_flags)
    verdict = "FAIL" if all_sq else "PASS"
    caught_by = "L2b_pencil_square" if all_sq else "none"
    notes = (
        "Every tested pencil P_0^{-1} P_j has exact square characteristic polynomial (Balanced OV signature)."
        if all_sq
        else "Full-rank forms and square-free/non-square pencil characteristic polynomials (pencil-blind)."
    )
    ks_cost: Optional[float] = None
    if ov_shape and not all_sq:
        o = len(matrices)
        v = n - o
        if v > o:
            ks_cost = ks_extended_log2_cost(o, v, q)  # display only
            if ks_extended_below_bar(o, v, q, security_bits):
                verdict = "WEAK_PARAMS"
                caught_by = "cost_ks_extended"
                notes = (
                    f"Pencil-blind, but extended Kipnis-Shamir costs about 2^{ks_cost:.1f} "
                    f"< 2^{security_bits}."
                )
    return CheckResult(
        layer="L2b_mq_pencil",
        target=name,
        verdict=verdict,
        metrics={
            "n": n,
            "min_rank": min_rank,
            "caught_by": caught_by,
            "pairs_tested": tested,
            "all_exact_square": all_sq,
            "min_deg_gcd": min(gcd_degs),
            "ks_ext_log2_cost": ks_cost,
        },
        notes=notes,
    )


# ---------------------------------------------------------------------------
# L3a: Invariant subspaces + exact DP noise-masking gate (Remark 1)
# ---------------------------------------------------------------------------

def prime_factors(n: int) -> List[int]:
    factors: List[int] = []
    d = 2
    x = n
    while d * d <= x:
        if x % d == 0:
            factors.append(d)
            while x % d == 0:
                x //= d
        d += 1
    if x > 1:
        factors.append(x)
    return factors


def primitive_root_mod_prime(p: int) -> int:
    pfs = prime_factors(p - 1)
    for g in range(2, p):
        if all(pow(g, (p - 1) // pf, p) != 1 for pf in pfs):
            return g
    raise RuntimeError(f"No primitive root found mod {p}")


def detect_split_degrees(f: Sequence[int], q: int) -> Tuple[int, int]:
    """Return (deg_linear_factors, deg_quadratic_factors) of square-free f over F_q.

    Uses exact Frobenius GCDs: gcd(f, X^q - X) and gcd(f_rem, X^{q^2} - X).
    """
    f_norm = poly_trim([c % q for c in f])
    x_poly = [0, 1]
    xq = poly_powmod(x_poly, q, f_norm, q)
    g1 = poly_gcd(f_norm, poly_sub(xq, x_poly, q), q)
    deg1 = len(g1) - 1

    f_rem, rem = poly_divmod(f_norm, g1, q)
    assert not rem
    if len(f_rem) <= 1:
        return deg1, 0
    xq2 = poly_powmod(x_poly, q * q, f_rem, q)
    g2 = poly_gcd(f_rem, poly_sub(xq2, x_poly, q), q)
    deg2 = len(g2) - 1
    return deg1, deg2


def cbd_support(eta: int) -> List[Tuple[int, int]]:
    """Exact integer weights for Centered Binomial Distribution CBD_eta."""
    return [(k - eta, math.comb(2 * eta, k)) for k in range(2 * eta + 1)]


def exact_weighted_sum_tvd(
    coeffs: Sequence[int], support: Sequence[Tuple[int, int]], q: int
) -> Tuple[Fraction, Fraction, int, Fraction]:
    """Exact DP convolution for S = sum_j coeffs[j] * e_j mod q.

    Returns (exact_tvd_from_uniform, exact_zero_support_fraction, zero_count, exact_chi2), where
    chi2(P || U) = q * sum_x P(x)^2 - 1.
    Uses only exact Python integers and Fractions (zero floating-point error).
    """
    dist = [0] * q
    dist[0] = 1
    for c in coeffs:
        c_mod = c % q
        acc = [0] * q
        for val, w in support:
            shift = (val * c_mod) % q
            shifted = dist[-shift:] + dist[:-shift] if shift else dist
            if w == 1:
                acc = [a + b for a, b in zip(acc, shifted)]
            else:
                acc = [a + w * b for a, b in zip(acc, shifted)]
        dist = acc

    total_w = sum(dist)
    l1_num = sum(abs(q * count - total_w) for count in dist)
    tvd = Fraction(l1_num, 2 * q * total_w)
    zeros = sum(1 for count in dist if count == 0)
    zero_frac = Fraction(zeros, q)
    chi2 = Fraction(q * sum(c * c for c in dist), total_w * total_w) - 1
    return tvd, zero_frac, zeros, chi2


def _largest_n_below(bound: Fraction) -> int:
    """Largest integer N with N < bound (bound > 0)."""
    return math.ceil(bound) - 1


def certified_safe_samples(
    tvd_upper: Fraction, chi2_1d: Fraction, threshold: Fraction, two_d: bool
) -> Optional[int]:
    """Largest N for which the N-sample distinguishing advantage is certified below threshold.

    Two valid upper bounds on TVD(P^N, U^N) are combined, and the larger safe N is kept:
      hybrid:          N * tvd_upper                        (tight for small N)
      Jensen+Pinsker:  sqrt(N * chi2 / 2)  for a 1D slot    (D_KL <= chi2, KL tensorizes)
                       sqrt(N * chi2)      for a 2D slot    (P_2D = P (x) P, so KL doubles)
    Returns None when the slot is exactly uniform (masked for every N).
    This is a lower bound on the samples an attacker needs, not an estimate of it.
    """
    if chi2_1d == 0:
        return None
    n_hybrid = _largest_n_below(threshold / tvd_upper) if tvd_upper > 0 else None
    pinsker_bound = (threshold * threshold) / chi2_1d if two_d else 2 * threshold * threshold / chi2_1d
    n_pinsker = _largest_n_below(pinsker_bound)
    return max(n for n in (n_hybrid, n_pinsker) if n is not None)


def certified_distinguishing_samples(tvd_lower: Fraction) -> Optional[int]:
    """N = ceil(2 / tvd^2): with this many samples the advantage is at least 1 - 1/e.

    Fuchs-van de Graaf gives BC(P, U) <= sqrt(1 - tvd^2), so BC(P^N, U^N) <= exp(-N tvd^2 / 2)
    and TVD(P^N, U^N) >= 1 - BC^N >= 1 - 1/e at N = 2 / tvd^2. tvd_lower must be a lower bound
    on the single-sample TVD (for a 2D slot, the 1D marginal's TVD).
    """
    if tvd_lower == 0:
        return None
    return math.ceil(2 / (tvd_lower * tvd_lower))


def check_linear_root_masking(
    name: str,
    d: int,
    q: int,
    alpha: int,
    eta: int,
    tvd_threshold: Fraction = Fraction(1, 20),
    n_samples: int = 2**64,
) -> CheckResult:
    """Check whether evaluation at a linear root alpha of X^d - 1 mod q is masked.

    The verdict is MASKED_INVARIANT when the N-sample advantage, for N = n_samples, is certified
    below tvd_threshold by min(N * TVD, sqrt(N * chi2 / 2)) (see certified_safe_samples). The
    attack must also guess the secret's projection s(alpha) among q values, which costs it
    roughly a further log q factor in samples; that factor is not credited here.
    """
    assert pow(alpha, d, q) == 1, f"{alpha} is not a root of X^{d} - 1 mod {q}"
    coeffs = [pow(alpha, j, q) for j in range(d)]
    tvd, zero_frac, zeros, chi2 = exact_weighted_sum_tvd(coeffs, cbd_support(eta), q)
    safe_n = certified_safe_samples(tvd, chi2, tvd_threshold, two_d=False)
    masked = safe_n is None or n_samples <= safe_n
    verdict = "MASKED_INVARIANT" if masked else "FAIL"
    return CheckResult(
        layer="L3a_subspace_masking",
        target=name,
        verdict=verdict,
        metrics={
            "d": d,
            "q": q,
            "alpha": alpha,
            "eta": eta,
            "tvd_exact": tvd,
            "tvd_float": float(tvd),
            "chi2_exact": chi2,
            "n_samples": n_samples,
            "max_masked_samples": safe_n,
            "distinguishing_samples": certified_distinguishing_samples(tvd),
            "zero_support_count": zeros,
            "zero_support_frac": zero_frac,
        },
        notes="Unmasked invariant subspace (projected error far from uniform)."
        if verdict == "FAIL"
        else "Invariant subspace present, but projected error is masked near uniform.",
    )


def check_quadratic_ntt_masking(
    name: str,
    d: int,
    q: int,
    gamma: int,
    eta: int,
    tvd_threshold: Fraction = Fraction(1, 20),
    n_samples: int = 2**64,
) -> CheckResult:
    """Check an irreducible quadratic slot X^2 - gamma dividing X^d + 1 mod q (e.g. ML-KEM).

    Since even and odd coordinates of e(X) mod (X^2 - gamma) are i.i.d. weighted sums
    S_even = sum_{k=0}^{d/2-1} e_{2k} gamma^k and S_odd = sum_{k=0}^{d/2-1} e_{2k+1} gamma^k,
    the exact 2D slot TVD satisfies tvd_1d <= tvd_2d <= min(1, 2 * tvd_1d).

    One slot suffices for X^d + 1: every other slot X^2 - gamma^j (j odd) has coefficients that
    are a signed permutation of gamma^k, and CBD noise is symmetric, so all slots share one
    distribution. Verdicts use min(N * tvd_2d_upper, sqrt(N * chi2_1d)), the 2D form of
    certified_safe_samples; the distinguishing count uses the 1D marginal's TVD, a lower bound
    on the 2D TVD. eta = 2 matches ML-KEM-768/1024; ML-KEM-512 uses eta_1 = 3 for
    its secret and key noise.
    """
    assert d % 2 == 0
    assert pow(gamma, d // 2, q) == q - 1, f"X^2 - {gamma} does not divide X^{d} + 1 mod {q}"
    assert pow(gamma, (q - 1) // 2, q) == q - 1, f"{gamma} is a square mod {q} (factor reducible)"
    coeffs = [pow(gamma, k, q) for k in range(d // 2)]
    tvd_1d, zero_frac, zeros, chi2_1d = exact_weighted_sum_tvd(coeffs, cbd_support(eta), q)
    tvd_2d_upper = min(Fraction(1), 2 * tvd_1d)
    safe_n = certified_safe_samples(tvd_2d_upper, chi2_1d, tvd_threshold, two_d=True)
    masked = safe_n is None or n_samples <= safe_n
    verdict = "MASKED_INVARIANT" if masked else "FAIL"
    return CheckResult(
        layer="L3a_subspace_masking",
        target=name,
        verdict=verdict,
        metrics={
            "d": d,
            "q": q,
            "gamma": gamma,
            "eta": eta,
            "tvd_1d_exact": tvd_1d,
            "tvd_2d_upper_exact": tvd_2d_upper,
            "tvd_2d_upper_float": float(tvd_2d_upper),
            "chi2_1d_exact": chi2_1d,
            "n_samples": n_samples,
            "max_masked_samples": safe_n,
            "distinguishing_samples": certified_distinguishing_samples(tvd_1d),
            "zero_support_count": zeros,
            "zero_support_frac": zero_frac,
        },
        notes="Quadratic NTT slot masked near uniform against single-slot projection attacks (Remark 1)."
        if verdict == "MASKED_INVARIANT"
        else "Quadratic slot noise not masked.",
    )


# ---------------------------------------------------------------------------
# Self-test & visibility tables
# ---------------------------------------------------------------------------

# Rows of the paper's Tables 1-3, filled by run_self_test() and printed by --latex-tables.
TABLE_ROWS: Dict[str, List[Tuple[object, ...]]] = {"t1": [], "t2": [], "t3": []}


def run_self_test() -> None:
    for key in TABLE_ROWS:
        TABLE_ROWS[key].clear()
    t0 = time.perf_counter()
    rng = random.Random(20261206)

    # 0. Sanity-check core primitives (inverse, nullspace, Cayley-Hamilton, exact sqrt)
    p_chk = 251
    M_chk = [[rng.randrange(p_chk) for _ in range(6)] for _ in range(6)]
    while fq_mat_inv(M_chk, p_chk) is None:
        M_chk = [[rng.randrange(p_chk) for _ in range(6)] for _ in range(6)]
    M_inv = fq_mat_inv(M_chk, p_chk)
    assert M_inv is not None
    prod = fq_mat_mul(M_chk, M_inv, p_chk)
    assert all(prod[i][j] == (1 if i == j else 0) for i in range(6) for j in range(6))

    chi_chk = fq_charpoly(M_chk, p_chk)
    assert len(chi_chk) == 7 and chi_chk[-1] == 1
    ch_eval = eval_poly_matrix(chi_chk, M_chk, p_chk)
    assert all(ch_eval[i][j] == 0 for i in range(6) for j in range(6)), "Cayley-Hamilton failed"

    h_test = [5, 3, 19, 1]
    h_sq = poly_mul(h_test, h_test, p_chk)
    assert poly_exact_sqrt(h_sq, p_chk) == h_test
    assert poly_exact_sqrt([h_sq[0] + 1] + h_sq[1:], p_chk) is None

    # -----------------------------------------------------------------------
    # L2a: Code Schur-square visibility sweep (GRS vs. Random, k = 5, q = 251)
    # -----------------------------------------------------------------------
    print("=== L2a: Code Schur-Square Visibility Sweep (k = 5, q = 251) ===")
    print(f"{'n':>4} | {'exp_C':>5} {'GRS_C':>5} {'Rnd_C':>5} | {'exp_D':>5} {'GRS_D':>5} {'Rnd_D':>5} | GRS verdict")
    print("-" * 74)
    q_code = 251
    k_code = 5
    for n in [6, 7, 8, 9, 10, 11, 12, 16, 20]:
        G_grs = make_grs_code(n, k_code, q_code, rng)
        G_rnd = make_random_code(n, k_code, q_code, rng)
        r_grs = check_schur_square(f"GRS[{n},{k_code}]", G_grs, n, q_code)
        r_rnd = check_schur_square(f"Rnd[{n},{k_code}]", G_rnd, n, q_code)

        mg, mr = r_grs.metrics, r_rnd.metrics
        # Exact theoretical GRS dimensions
        assert mg["primal_sq_rank"] == min(n, 2 * k_code - 1)
        assert mg["dual_sq_rank"] == min(n, 2 * (n - k_code) - 1)
        # Random control passes at every size
        assert r_rnd.verdict == "PASS", f"Unexpected fail on random code n={n}: {r_rnd}"
        # Visibility transitions:
        #   n in {6, 7}: both primal and dual saturate -> blind (PASS)
        #   n in {8, 9}: primal still blind, dual already catches it -> FAIL
        #   n = 10:      primal and dual both catch it -> FAIL
        #   n >= 11:     dual saturates again; primal alone catches it -> FAIL
        primal_def = mg["primal_sq_rank"] < mg["primal_expected"]
        dual_def = mg["dual_sq_rank"] < mg["dual_expected"]
        if n <= 7:
            assert r_grs.verdict == "PASS" and not primal_def and not dual_def
            vis = "BLIND (both saturated)"
        elif n <= 9:
            assert r_grs.verdict == "FAIL" and not primal_def and dual_def
            vis = "CAUGHT BY DUAL ONLY"
        elif n == 10:
            assert r_grs.verdict == "FAIL" and primal_def and dual_def
            vis = "CAUGHT BY PRIMAL+DUAL"
        else:
            assert r_grs.verdict == "FAIL" and primal_def and not dual_def
            vis = "CAUGHT BY PRIMAL ONLY"
        TABLE_ROWS["t1"].append((
            n, mg["primal_expected"], mg["primal_sq_rank"], mr["primal_sq_rank"],
            mg["dual_expected"], mg["dual_sq_rank"], mr["dual_sq_rank"], vis,
        ))
        print(
            f"{n:>4} | {mg['primal_expected']:>5} {mg['primal_sq_rank']:>5} {mr['primal_sq_rank']:>5} | "
            f"{mg['dual_expected']:>5} {mg['dual_sq_rank']:>5} {mr['dual_sq_rank']:>5} | {vis}"
        )

    # -----------------------------------------------------------------------
    # L2b: MQ polar-pencil sweep (Oil-and-Vinegar, o = 5, q = 251)
    # -----------------------------------------------------------------------
    print("\n=== L2b: MQ Polar-Pencil Phase Transition (o = 5, q = 251) ===")
    print(f"{'case':>14} | {'n':>3} | {'min_rk':>6} | {'all_sq':>6} | {'min_gcd':>7} | verdict & layer")
    print("-" * 74)
    q_mq = 251
    o_fixed = 5
    for v in [3, 4, 5, 6, 7, 10]:
        Ps = make_ov_instance(o_fixed, v, m_eqs=5, q=q_mq, rng=rng)
        res = check_mq_pencil(f"OV(o={o_fixed},v={v})", Ps, q_mq, ov_shape=True)
        m = res.metrics
        if v < o_fixed:
            assert res.verdict == "FAIL" and m["caught_by"] == "L1_rank" and m["min_rank"] <= 2 * v
        elif v == o_fixed:
            assert res.verdict == "FAIL" and m["caught_by"] == "L2b_pencil_square"
            assert m["min_rank"] == o_fixed + v and m["all_exact_square"] is True
            assert m["min_deg_gcd"] >= o_fixed
        else:
            # Pencil-blind; at toy q the extended Kipnis-Shamir cost is far below 2^128.
            assert res.verdict == "WEAK_PARAMS" and m["min_rank"] == o_fixed + v
            assert m["all_exact_square"] is False and ks_extended_below_bar(o_fixed, v, q_mq, 128)
        TABLE_ROWS["t2"].append((
            f"OV($o = {o_fixed}, v = {v}$)", m["n"], m["min_rank"], m["all_exact_square"],
            m["min_deg_gcd"], res.verdict, m["caught_by"], m.get("ks_ext_log2_cost"),
        ))
        print(
            f"{res.target:>14} | {m['n']:>3} | {m['min_rank']:>6} | "
            f"{str(m['all_exact_square']):>6} | {str(m['min_deg_gcd']):>7} | "
            f"{res.verdict} ({m['caught_by']}"
            + (f", KS-ext ~2^{m['ks_ext_log2_cost']:.1f})" if m.get("ks_ext_log2_cost") is not None else ")")
        )

    # Deployed-size cost check (cost formula only; no key is built): UOV-Is shape, o = 44,
    # v = 68, over a field of 256 elements. The formula is field-size only, so q = 256 is fine here.
    uov_is_cost = ks_extended_log2_cost(44, 68, 256)  # display only
    assert not ks_extended_below_bar(44, 68, 256, 128)
    TABLE_ROWS["t2"].append(("UOV-Is shape $(44, 68, 256)$", 112, None, None, None, "UOV", "", uov_is_cost))
    print(f"{'UOV-Is shape':>14} | 112 | (cost formula only)        | KS-ext ~2^{uov_is_cost:.1f} > 2^128")

    rnd_mq = make_random_symmetric_mq(n=10, m_eqs=5, q=q_mq, rng=rng)
    res_rnd_mq = check_mq_pencil("RandomMQ(n=10)", rnd_mq, q_mq)
    assert res_rnd_mq.verdict == "PASS"
    mr = res_rnd_mq.metrics
    TABLE_ROWS["t2"].append((
        "Random MQ ($n = 10$)", mr["n"], mr["min_rank"], mr["all_exact_square"],
        mr["min_deg_gcd"], res_rnd_mq.verdict, mr["caught_by"], None,
    ))
    print(
        f"{res_rnd_mq.target:>14} | {mr['n']:>3} | {mr['min_rank']:>6} | "
        f"{str(mr['all_exact_square']):>6} | {str(mr['min_deg_gcd']):>7} | "
        f"{res_rnd_mq.verdict} ({mr['caught_by']})"
    )

    # -----------------------------------------------------------------------
    # L3a: Invariant-subspace split check + exact DP noise-masking gate
    # -----------------------------------------------------------------------
    print("\n=== L3a: Exact Subspace + Noise-Masking Gate (Remark 1) ===")
    q_kyber = 3329
    g_kyber = primitive_root_mod_prime(q_kyber)

    # Confirm exact factorization degrees via Frobenius GCD
    f_weak = [-1] + [0] * 63 + [1]       # X^64 - 1
    f_mlkem = [1] + [0] * 255 + [1]      # X^256 + 1
    d1_w, d2_w = detect_split_degrees(f_weak, q_kyber)
    d1_m, d2_m = detect_split_degrees(f_mlkem, q_kyber)
    assert (d1_w, d2_w) == (64, 0), f"Expected 64 linear factors, got {(d1_w, d2_w)}"
    assert (d1_m, d2_m) == (0, 256), f"Expected 128 quadratic factors, got {(d1_m, d2_m)}"
    print(f"Frobenius split check mod 3329: X^64-1 -> {d1_w} linear; X^256+1 -> {d2_m // 2} irreducible quadratics.")

    # Root-order sweep on X^64 - 1 mod 3329, CBD_2
    print("\n--- Root-order sweep: X^64 - 1 mod 3329, eta = 2 ---")
    print("safe_N: largest N certified masked (advantage < 1/20); dist_N: N certified distinguishable (adv >= 1-1/e)")
    print(f"{'order':>6} | {'alpha':>6} | {'exact_TVD':>12} | {'exact_chi2':>12} | {'zero_bins':>11} | {'safe_N':>9} | {'dist_N':>9} | verdict @ N=2^64")
    print("-" * 104)
    for order in [1, 2, 4, 8, 16, 32, 64]:
        alpha = pow(g_kyber, (q_kyber - 1) // order, q_kyber)
        res = check_linear_root_masking(f"order_{order}", d=64, q=q_kyber, alpha=alpha, eta=2)
        m = res.metrics
        if order in (1, 2):
            assert res.verdict == "FAIL" and m["tvd_exact"] > Fraction(9, 10)
            assert m["zero_support_frac"] > Fraction(9, 10)
        elif order == 4:
            assert res.verdict == "FAIL" and m["tvd_exact"] > Fraction(1, 2)
        elif order == 8:
            # Masked for one sample, certified distinguishable long before 2^64 samples.
            assert m["tvd_exact"] < Fraction(1, 20) and res.verdict == "FAIL"
            assert m["distinguishing_samples"] < 2**64
        else:
            assert res.verdict == "MASKED_INVARIANT"
        safe_n, dist_n = m["max_masked_samples"], m["distinguishing_samples"]
        # The certified-safe count can never exceed the certified-distinguishable count.
        assert safe_n is None or dist_n is None or safe_n < dist_n
        fmt = lambda n: "inf" if n is None else ("0" if n == 0 else f"2^{math.log2(n):.1f}")
        TABLE_ROWS["t3"].append((
            str(order), m["tvd_exact"], m["chi2_exact"], safe_n, dist_n, res.verdict, False,
        ))
        print(
            f"{order:>6} | {alpha:>6} | {m['tvd_float']:>12.6e} | {float(m['chi2_exact']):>12.6e} | "
            f"{m['zero_support_count']:>5}/{q_kyber:<5} | {fmt(safe_n):>9} | {fmt(dist_n):>9} | {res.verdict}"
        )

    # Full FIPS 203 ML-KEM quadratic NTT slot control (X^256 + 1 mod 3329, eta = 2)
    gamma_mlkem = pow(g_kyber, (q_kyber - 1) // 256, q_kyber)
    res_mlkem = check_quadratic_ntt_masking(
        "ML-KEM(X^256+1,q=3329,eta=2)", d=256, q=q_kyber, gamma=gamma_mlkem, eta=2
    )
    mm = res_mlkem.metrics
    assert res_mlkem.verdict == "MASKED_INVARIANT"
    assert mm["zero_support_count"] == 0
    assert mm["tvd_2d_upper_exact"] < Fraction(1, 10**6)
    assert mm["max_masked_samples"] is None or mm["max_masked_samples"] > 2**128
    assert mm["max_masked_samples"] < mm["distinguishing_samples"]
    TABLE_ROWS["t3"].append((
        "ML-KEM ($X^{256}+1$)", mm["tvd_2d_upper_exact"], mm["chi2_1d_exact"],
        mm["max_masked_samples"], mm["distinguishing_samples"], res_mlkem.verdict, True,
    ))
    print(
        f"\nML-KEM control (X^256+1 mod 3329, X^2-{gamma_mlkem}, eta=2), each slot individually, "
        f"single-slot projection attacks: TVD_2D <= {mm['tvd_2d_upper_float']:.3e}, "
        f"safe_N = 2^{math.log2(mm['max_masked_samples']):.1f}, zero_bins={mm['zero_support_count']}/{q_kyber} "
        f"-> {res_mlkem.verdict}"
    )

    # Noise-width sweep (cf. Peikert, SCN 2016) on X^32 - 1 mod 31 at alpha = 1
    print("\n--- Noise-width sweep (cf. Peikert): X^32 - 1 mod 31, alpha = 1 ---")
    print("(single-sample verdicts; max_N is the largest sample count still masked)")
    print(f"{'eta':>5} | {'exact_TVD':>12} | {'zero_bins':>9} | {'max_N':>6} | verdict @ N=1")
    print("-" * 60)
    prev_tvd: Optional[Fraction] = None
    tvds_peikert: List[Fraction] = []
    for eta in [1, 2, 4, 8, 16]:
        res = check_linear_root_masking(f"width_eta={eta}", d=32, q=31, alpha=1, eta=eta, n_samples=1)
        m = res.metrics
        tvd_cur: Fraction = m["tvd_exact"]  # type: ignore[assignment]
        if prev_tvd is not None:
            assert tvd_cur < prev_tvd, "Expected strictly decreasing TVD with increasing noise width"
        prev_tvd = tvd_cur
        tvds_peikert.append(tvd_cur)
        print(
            f"{eta:>5} | {m['tvd_float']:>12.6e} | "
            f"{m['zero_support_count']:>4}/31   | {m['max_masked_samples']:>6} | {res.verdict}"
        )
    assert tvds_peikert[0] > Fraction(2, 5) and tvds_peikert[-1] < Fraction(1, 100)

    elapsed = time.perf_counter() - t0
    print(f"\nALL SELF-TESTS PASSED in {elapsed:.2f}s (exact arithmetic, zero dependencies).")
    print(f"SHA-256 of this file: {file_sha256()}")


def file_sha256() -> str:
    with open(os.path.abspath(__file__), "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


# ---------------------------------------------------------------------------
# LaTeX tables (the paper's Tables 1-3, generated from the self-test's own results)
# ---------------------------------------------------------------------------

def _tex_sci(x: Fraction, digits: int = 2) -> str:
    """Fraction -> '$d.dd \\times 10^{e}$' (formatting only; the value itself is exact)."""
    if x == 0:
        return "$0$"
    mant, exp = f"{float(x):.{digits}e}".split("e")
    return f"${mant} \\times 10^{{{int(exp)}}}$"


def _tex_pow2(n: Optional[int]) -> str:
    if n is None:
        return "$\\infty$"
    if n == 0:
        return "$0$"
    return f"$2^{{{math.log2(n):.1f}}}$"


def latex_tables() -> Dict[str, str]:
    import contextlib
    import io
    with contextlib.redirect_stdout(io.StringIO()):
        run_self_test()
    regime = {
        "BLIND (both saturated)": "Blind (both saturated)",
        "CAUGHT BY DUAL ONLY": "Caught by dual only",
        "CAUGHT BY PRIMAL+DUAL": "Caught by primal + dual",
        "CAUGHT BY PRIMAL ONLY": "Caught by primal only",
    }
    t1 = ["\\begin{tabular}{@{}rrrrrrrl@{}}", "\\toprule",
          "$n$ & exp$_C$ & GRS$_C$ & Rnd$_C$ & exp$_D$ & GRS$_D$ & Rnd$_D$ & GRS visibility regime \\\\",
          "\\midrule"]
    for n, ec, gc, rc, ed, gd, rd, vis in TABLE_ROWS["t1"]:
        t1.append(f"{n} & {ec} & {gc} & {rc} & {ed} & {gd} & {rd} & {regime[vis]} \\\\")
    t1 += ["\\bottomrule", "\\end{tabular}"]

    t2 = ["\\begin{tabular}{@{}lrrrrl@{}}", "\\toprule",
          "Instance & $n$ & min rank & All sq? & min deg gcd & Verdict and layer \\\\", "\\midrule"]
    for name, n, mrk, allsq, gcd, verdict, caught, cost in TABLE_ROWS["t2"]:
        if verdict == "UOV":
            t2.append(f"{name} & {n} & \\multicolumn{{3}}{{c}}{{(cost formula only)}} & "
                      f"KS-ext $\\approx 2^{{{cost:.1f}}} > 2^{{128}}$ \\\\")
            continue
        sq = "---" if allsq is None else ("True" if allsq else "False")
        g = "---" if gcd is None else str(gcd)
        lay = caught.replace("_", "\\_")
        if verdict == "WEAK_PARAMS":
            v_txt = f"\\texttt{{WEAK\\_PARAMS}} (KS-ext $\\approx 2^{{{cost:.1f}}}$)"
        else:
            v_txt = f"\\texttt{{{verdict}}} ({lay})"
        t2.append(f"{name} & {n} & {mrk} & {sq} & {g} & {v_txt} \\\\")
    t2 += ["\\bottomrule", "\\end{tabular}"]

    t3 = ["\\begin{tabular}{@{}lrrrrl@{}}", "\\toprule",
          "Order & TVD & $\\chi^2$ & safe\\_N & dist\\_N & Verdict @ $N = 2^{64}$ \\\\", "\\midrule"]
    for label, tvd, chi2, safe_n, dist_n, verdict, is_2d in TABLE_ROWS["t3"]:
        tvd_txt = ("$\\le$ " if is_2d else "") + _tex_sci(tvd)
        v_txt = "\\texttt{" + verdict.replace("_", "\\_") + "}"
        t3.append(f"{label} & {tvd_txt} & {_tex_sci(chi2)} & {_tex_pow2(safe_n)} & {_tex_pow2(dist_n)} & {v_txt} \\\\")
    t3 += ["\\bottomrule", "\\end{tabular}"]
    return {"table1": "\n".join(t1) + "\n", "table2": "\n".join(t2) + "\n", "table3": "\n".join(t3) + "\n"}


def main() -> int:
    if "--self-test" in sys.argv:
        run_self_test()
        return 0
    if "--latex-tables" in sys.argv:
        tables = latex_tables()
        idx = sys.argv.index("--latex-tables")
        out_dir = sys.argv[idx + 1] if idx + 1 < len(sys.argv) else None
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
            for name, body in tables.items():
                with open(os.path.join(out_dir, f"{name}.tex"), "w") as fh:
                    fh.write(f"% Generated by invariants_bench.py --latex-tables (SHA-256 {file_sha256()}); do not edit.\n")
                    fh.write(body)
        else:
            for name, body in tables.items():
                print(f"% --- {name} ---")
                print(body)
        return 0
    print("Usage: python3 invariants_bench.py --self-test | --latex-tables [DIR]")
    return 1



if __name__ == "__main__":
    raise SystemExit(main())