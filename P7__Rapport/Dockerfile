FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
    inkscape latexmk texlive-bibtex-extra texlive-fonts-recommended \
    texlive-lang-european texlive-latex-extra \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /report
COPY . .
RUN latexmk -pdf -shell-escape -halt-on-error -jobname=rapport master.tex

CMD ["cat", "/report/rapport.pdf"]
