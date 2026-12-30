/*
 * pele_mlp.c — Pure C99 batched ResidualMLP & Deep-Ensemble forward kernel.
 *
 * Architecture per member:
 *   x_s = (x - x_mean) * x_inv_std
 *   h0  = silu(x_s @ W1 + b1)
 *   r1  = silu(h0  @ W2 + b2)
 *   h1  = h0 + (r1 @ W3 + b3)
 *   y   = (h1 @ W4 + b4) * y_std + y_mean
 *
 * Compiled on-the-fly with:
 *   gcc -O3 -march=native -shared -fPIC -o libpele_mlp.so pele_mlp.c -lm
 *
 * Zero external dependencies beyond libc/libm. Thread-safe and reentrant.
 */

#include <math.h>
#include <stddef.h>
#include <stdlib.h>
#include <string.h>

#define STACK_MAX_DIM 256

static inline double silu_d(double z) {
    if (z >= 0.0) {
        double ez = exp(-z);
        return z / (1.0 + ez);
    } else {
        double ez = exp(z);
        return (z * ez) / (1.0 + ez);
    }
}

static void matvec_add(
    const double *restrict x,
    const double *restrict W,
    const double *restrict b,
    double *restrict y,
    int in_d,
    int out_d
) {
    for (int j = 0; j < out_d; ++j) {
        y[j] = b[j];
    }
    for (int i = 0; i < in_d; ++i) {
        const double xi = x[i];
        const double *restrict w_row = W + (size_t)i * (size_t)out_d;
        for (int j = 0; j < out_d; ++j) {
            y[j] += xi * w_row[j];
        }
    }
}

void pele_mlp_forward_batch(
    const double *restrict X,
    int N,
    int in_dim,
    int hidden_dim,
    int out_dim,
    const double *restrict x_mean,
    const double *restrict x_inv_std,
    const double *restrict W1,
    const double *restrict b1,
    const double *restrict W2,
    const double *restrict b2,
    const double *restrict W3,
    const double *restrict b3,
    const double *restrict W4,
    const double *restrict b4,
    const double *restrict y_mean,
    const double *restrict y_std,
    double *restrict out
) {
    if (N <= 0 || in_dim <= 0 || hidden_dim <= 0 || out_dim <= 0) {
        return;
    }

    double xs_stack[STACK_MAX_DIM];
    double h0_stack[STACK_MAX_DIM];
    double r1_stack[STACK_MAX_DIM];
    double h1_stack[STACK_MAX_DIM];

    double *xs = (in_dim <= STACK_MAX_DIM)
        ? xs_stack : (double *)malloc((size_t)in_dim * sizeof(double));
    double *h0 = (hidden_dim <= STACK_MAX_DIM)
        ? h0_stack : (double *)malloc((size_t)hidden_dim * sizeof(double));
    double *r1 = (hidden_dim <= STACK_MAX_DIM)
        ? r1_stack : (double *)malloc((size_t)hidden_dim * sizeof(double));
    double *h1 = (hidden_dim <= STACK_MAX_DIM)
        ? h1_stack : (double *)malloc((size_t)hidden_dim * sizeof(double));

    if (!xs || !h0 || !r1 || !h1) {
        if (in_dim > STACK_MAX_DIM) free(xs);
        if (hidden_dim > STACK_MAX_DIM) { free(h0); free(r1); free(h1); }
        return;
    }

    for (int n = 0; n < N; ++n) {
        const double *restrict x_row = X + (size_t)n * (size_t)in_dim;
        for (int i = 0; i < in_dim; ++i) {
            xs[i] = (x_row[i] - x_mean[i]) * x_inv_std[i];
        }

        /* Stem: h0 = silu(xs @ W1 + b1) */
        matvec_add(xs, W1, b1, h0, in_dim, hidden_dim);
        for (int j = 0; j < hidden_dim; ++j) {
            h0[j] = silu_d(h0[j]);
        }

        /* ResBlock: r1 = silu(h0 @ W2 + b2); h1 = h0 + (r1 @ W3 + b3) */
        matvec_add(h0, W2, b2, r1, hidden_dim, hidden_dim);
        for (int j = 0; j < hidden_dim; ++j) {
            r1[j] = silu_d(r1[j]);
        }
        matvec_add(r1, W3, b3, h1, hidden_dim, hidden_dim);
        for (int j = 0; j < hidden_dim; ++j) {
            h1[j] += h0[j];
        }

        /* Output head: y = (h1 @ W4 + b4) * y_std + y_mean */
        double *restrict y_row = out + (size_t)n * (size_t)out_dim;
        matvec_add(h1, W4, b4, y_row, hidden_dim, out_dim);
        for (int k = 0; k < out_dim; ++k) {
            y_row[k] = y_row[k] * y_std[k] + y_mean[k];
        }
    }

    if (in_dim > STACK_MAX_DIM) free(xs);
    if (hidden_dim > STACK_MAX_DIM) {
        free(h0);
        free(r1);
        free(h1);
    }
}

void pele_mlp_ensemble_forward_batch(
    const double *restrict X,
    int M,
    int N,
    int in_dim,
    int hidden_dim,
    int out_dim,
    const double *restrict x_mean_all,
    const double *restrict x_inv_std_all,
    const double *restrict W1_all,
    const double *restrict b1_all,
    const double *restrict W2_all,
    const double *restrict b2_all,
    const double *restrict W3_all,
    const double *restrict b3_all,
    const double *restrict W4_all,
    const double *restrict b4_all,
    const double *restrict y_mean_all,
    const double *restrict y_std_all,
    double *restrict mean_out,
    double *restrict std_out
) {
    if (M <= 0 || N <= 0 || in_dim <= 0 || hidden_dim <= 0 || out_dim <= 0) {
        return;
    }

    const size_t stride_no = (size_t)N * (size_t)out_dim;
    double *all_preds = (double *)malloc((size_t)M * stride_no * sizeof(double));
    if (!all_preds) {
        return;
    }

    const size_t s_in = (size_t)in_dim;
    const size_t s_h = (size_t)hidden_dim;
    const size_t s_out = (size_t)out_dim;
    const size_t s_w1 = s_in * s_h;
    const size_t s_w2 = s_h * s_h;
    const size_t s_w3 = s_h * s_h;
    const size_t s_w4 = s_h * s_out;

    for (int m = 0; m < M; ++m) {
        pele_mlp_forward_batch(
            X, N, in_dim, hidden_dim, out_dim,
            x_mean_all + (size_t)m * s_in,
            x_inv_std_all + (size_t)m * s_in,
            W1_all + (size_t)m * s_w1,
            b1_all + (size_t)m * s_h,
            W2_all + (size_t)m * s_w2,
            b2_all + (size_t)m * s_h,
            W3_all + (size_t)m * s_w3,
            b3_all + (size_t)m * s_h,
            W4_all + (size_t)m * s_w4,
            b4_all + (size_t)m * s_out,
            y_mean_all + (size_t)m * s_out,
            y_std_all + (size_t)m * s_out,
            all_preds + (size_t)m * stride_no
        );
    }

    const double inv_m = 1.0 / (double)M;
    memset(mean_out, 0, stride_no * sizeof(double));
    for (int m = 0; m < M; ++m) {
        const double *restrict pm = all_preds + (size_t)m * stride_no;
        for (size_t idx = 0; idx < stride_no; ++idx) {
            mean_out[idx] += pm[idx];
        }
    }
    for (size_t idx = 0; idx < stride_no; ++idx) {
        mean_out[idx] *= inv_m;
    }

    memset(std_out, 0, stride_no * sizeof(double));
    for (int m = 0; m < M; ++m) {
        const double *restrict pm = all_preds + (size_t)m * stride_no;
        for (size_t idx = 0; idx < stride_no; ++idx) {
            double diff = pm[idx] - mean_out[idx];
            std_out[idx] += diff * diff;
        }
    }
    for (size_t idx = 0; idx < stride_no; ++idx) {
        std_out[idx] = sqrt(std_out[idx] * inv_m);
    }

    free(all_preds);
}
