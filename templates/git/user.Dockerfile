RUN git config --global user.name "$GIT_AUTHOR_NAME" && \
    git config --global user.email "$GIT_AUTHOR_EMAIL" && \
    git config --global alias.co checkout && \
    git config --global alias.br branch && \
    git config --global alias.ci commit && \
    git config --global alias.st status && \
    git config --global alias.ll "log --oneline -45" && \
    git config --global init.defaultBranch main && \
    echo 'ssh-agent-ensure' >> "$HOME/.bashrc"

RUN mkdir -p $HOME/.ssh && \
    chmod 700 $HOME/.ssh && \
    if [ -n "$SSH_KNOWN_HOSTS" ]; then \
        ssh-keyscan $SSH_KNOWN_HOSTS >> $HOME/.ssh/known_hosts && \
        chmod 600 $HOME/.ssh/known_hosts; \
    fi
