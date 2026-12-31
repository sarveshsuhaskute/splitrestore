# A realistic bad release: somebody mistyped a database name. The process starts and answers, but it cannot work.
FROM medroute-app:1.0.0
USER root
RUN sed -i 's/"medroute_orders"/"medroute_ordres"/' medroute/selfhosted.py && grep -q medroute_ordres medroute/selfhosted.py
USER app
