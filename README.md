## Add a dataset

```bash
curl -X POST http://localhost:8000/api/datasets/upload \
  -F "name=DATASET_NAME" \
  -F "file=@/path/to/dataset.csv"
```
