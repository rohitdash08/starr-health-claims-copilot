CREATE TABLE IF NOT EXISTS app.policy_chunks (
 plan text NOT NULL, version text NOT NULL, model text NOT NULL,
 clause text NOT NULL, quote text NOT NULL, embedding public.vector(384) NOT NULL,
 PRIMARY KEY (plan,version,model,clause)
);
