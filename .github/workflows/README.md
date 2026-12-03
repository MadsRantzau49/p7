# Run local CI

```bash
curl -s https://raw.githubusercontent.com/nektos/act/master/install.sh -o install-act.sh
sudo bash install-act.sh -b /usr/local/bin
```
Choose medium size

To run CI

```bash
act --secret-file .env
```
